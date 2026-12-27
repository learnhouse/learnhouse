"""
Fire-and-forget webhook delivery engine.

Mirrors the analytics ``track()`` pattern: wraps work in
``asyncio.create_task()`` so the calling request is never blocked.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional
from uuid import uuid4

import httpx
from sqlmodel import select, col, delete

from src.core.events.database import _async_session_factory
from src.db.webhooks import WebhookEndpoint, WebhookDeliveryLog
from src.services.utils.bounded_body import body_chunks
from src.services.utils.ssrf_guard import (
    SSRFBlockedError,
    assert_connected_peer_allowed,
    pinned_transport,
    resolve_and_validate_url,
)
from src.services.webhooks.crypto import decrypt_secret, compute_signature
from src.services.webhooks.events import validate_event_data

logger = logging.getLogger(__name__)

# Strong references to fire-and-forget tasks so the GC does not collect them
# before they complete (Python 3.12+ only keeps weak refs in the event loop).
_background_tasks: set = set()

# Lazy singleton httpx client for outgoing webhook requests
_webhook_client: httpx.AsyncClient | None = None

MAX_ATTEMPTS = 3
# Exponential backoff delays in seconds: 1, 4, 16
BACKOFF_DELAYS = [1, 4, 16]
LOG_RETENTION_PER_ENDPOINT = 200
# Only the first 500 bytes of a response are ever persisted, so there is no
# reason to read more. The endpoint URL is user-supplied and delivery runs
# fire-and-forget in the shared worker, so an endless (or gzip-bombed) response
# body must never be buffered or decompressed here.
MAX_RESPONSE_BYTES = 8 * 1024
# Delivery logs are shown to org admins; the guard's own message names the
# resolved address, which would reveal internal IPs.
_SSRF_BLOCKED_MESSAGE = "Blocked: the endpoint resolves to a non-public address"
# Bound concurrent outbound requests across all orgs in this worker so an
# event burst can't open thousands of sockets at once.
MAX_CONCURRENT_DELIVERIES = 20
_delivery_semaphore = asyncio.Semaphore(MAX_CONCURRENT_DELIVERIES)
# Short-lived "does this org have any active endpoint" flag, so events from
# orgs without webhooks (the common case) don't spawn a task + DB query each.
ACTIVE_CACHE_KEY = "webhooks:has_active:{org_id}"
ACTIVE_CACHE_TTL_SECONDS = 30


def _active_cache_get(org_id: int) -> Optional[bool]:
    from src.core.redis import get_redis_client

    r = get_redis_client()
    if r is None:
        return None
    try:
        v = r.get(ACTIVE_CACHE_KEY.format(org_id=org_id))
    except Exception:
        return None
    if v is None:
        return None
    return v in (b"1", "1")


def _active_cache_set(org_id: int, has_active: bool) -> None:
    from src.core.redis import get_redis_client

    r = get_redis_client()
    if r is None:
        return
    try:
        r.set(
            ACTIVE_CACHE_KEY.format(org_id=org_id),
            "1" if has_active else "0",
            ex=ACTIVE_CACHE_TTL_SECONDS,
        )
    except Exception:
        pass


def invalidate_active_endpoint_cache(org_id: int) -> None:
    """Call after creating/updating/deleting an org's endpoints."""
    from src.core.redis import get_redis_client

    r = get_redis_client()
    if r is None:
        return
    try:
        r.delete(ACTIVE_CACHE_KEY.format(org_id=org_id))
    except Exception:
        pass


def _get_webhook_client() -> httpx.AsyncClient:
    global _webhook_client
    if _webhook_client is None:
        _webhook_client = httpx.AsyncClient(
            transport=pinned_transport(),
            timeout=10.0,
            follow_redirects=False,
            headers={"User-Agent": "LearnHouse-Webhooks/1.0"},
        )
    return _webhook_client


async def close_webhook_client() -> None:
    """Shutdown hook -- call from the app shutdown event."""
    global _webhook_client
    if _webhook_client is not None:
        await _webhook_client.aclose()
        _webhook_client = None


async def _read_capped_body(response: httpx.Response) -> str:
    """Read at most MAX_RESPONSE_BYTES of a streamed response body.

    Breaking out of the iterator aborts the transfer; the surrounding
    ``client.stream`` context closes the connection on exit.
    """
    declared = response.headers.get("content-length")
    if declared:
        try:
            if int(declared) > MAX_RESPONSE_BYTES:
                return ""
        except ValueError:
            pass

    chunks = []
    total = 0
    try:
        async for chunk in body_chunks(response):
            chunks.append(chunk)
            total += len(chunk)
            if total >= MAX_RESPONSE_BYTES:
                break
    except httpx.DecodingError:
        # The endpoint did answer: an unreadable body is no reason to deliver again.
        logger.debug("Webhook response body could not be unpacked")

    return b"".join(chunks)[:MAX_RESPONSE_BYTES].decode("utf-8", errors="replace")


@dataclass
class _EndpointInfo:
    """Lightweight snapshot of a WebhookEndpoint -- no ORM session needed."""
    id: int
    webhook_uuid: str
    url: str
    secret_encrypted: str
    events: list


async def dispatch_webhooks(
    event_name: str,
    org_id: int,
    data: dict,
    webhook_ids: Optional[List[int]] = None,
) -> None:
    """
    Public entry point. Schedules webhook delivery as a background task.

    Args:
        event_name: The event that occurred (e.g. "course_completed").
        org_id: The organization where the event happened.
        data: Event-specific payload data.
        webhook_ids: If provided, only deliver to these specific endpoints
                     (used by the test/ping feature).
    """
    validate_event_data(event_name, data)
    if not webhook_ids:
        # Same events feed EE integrations (CRM sync); test pings don't.
        from src.core.ee_hooks import notify_ee_event

        notify_ee_event(event_name, org_id, data)
        # Publish events also ping IndexNow for orgs that opted in (no-op otherwise).
        from src.services.seo.indexnow import notify_event as notify_indexnow

        notify_indexnow(event_name, org_id, data)
    if not webhook_ids and _active_cache_get(org_id) is False:
        return
    task = asyncio.create_task(
        _deliver_webhooks(event_name, org_id, data, webhook_ids)
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    task.add_done_callback(
        lambda t: logger.error("Webhook delivery batch failed: %s", t.exception())
        if not t.cancelled() and t.exception() else None
    )


async def _org_plan_includes_webhooks(org_id: int, db_session) -> bool:
    """Endpoints outlive a downgrade; stop delivering once the plan lapses.

    Only a definite "not entitled" stops delivery. A lookup that errors for
    any other reason delivers, so a transient failure doesn't silently drop a
    paying org's events.
    """
    from fastapi import HTTPException
    from src.security.features_utils.plan_check import check_org_plan

    try:
        await check_org_plan(org_id, "pro", "Webhooks", db_session, feature="webhooks")
    except HTTPException as exc:
        return exc.status_code != 403
    except Exception:
        logger.warning("Plan lookup failed for webhooks of org %s", org_id, exc_info=True)
    return True


async def _deliver_webhooks(
    event_name: str,
    org_id: int,
    data: dict,
    webhook_ids: Optional[List[int]],
) -> None:
    """Background task that queries matching endpoints and delivers payloads."""
    try:
        # Short-lived DB session -- fetch endpoint data then release immediately.
        endpoints: list[_EndpointInfo] = []
        async with _async_session_factory() as db_session:
            if webhook_ids:
                # Always scope by org_id even when targeting specific ids, so a
                # mismatched/forged id list can never deliver an org's event
                # payload to an endpoint belonging to a different organization.
                statement = select(WebhookEndpoint).where(
                    WebhookEndpoint.id.in_(webhook_ids),  # type: ignore
                    WebhookEndpoint.org_id == org_id,
                    WebhookEndpoint.is_active == True,
                )
            else:
                statement = select(WebhookEndpoint).where(
                    WebhookEndpoint.org_id == org_id,
                    WebhookEndpoint.is_active == True,
                )
            rows = (await db_session.execute(statement)).scalars().all()
            if not webhook_ids:
                _active_cache_set(org_id, bool(rows))
            if rows and not await _org_plan_includes_webhooks(org_id, db_session):
                return
            for ep in rows:
                if webhook_ids or event_name in (ep.events or []):
                    endpoints.append(_EndpointInfo(
                        id=ep.id,  # type: ignore
                        webhook_uuid=ep.webhook_uuid,
                        url=ep.url,
                        secret_encrypted=ep.secret_encrypted,
                        events=ep.events or [],
                    ))

        # All HTTP work happens outside the DB session. Endpoints are served
        # side by side (the semaphore still bounds open requests): one slow or
        # failing endpoint, retried for up to ~35 s, must not hold back every
        # other endpoint's delivery of the same event.
        async def _deliver_one(ep_info: _EndpointInfo) -> None:
            try:
                await _deliver_to_endpoint(ep_info, event_name, org_id, data)
            except Exception:
                logger.error(
                    "Webhook delivery failed for endpoint %s event %s org %s",
                    ep_info.webhook_uuid,
                    event_name,
                    org_id,
                    exc_info=True,
                )

        await asyncio.gather(*(_deliver_one(ep_info) for ep_info in endpoints))

    except Exception:
        logger.warning(
            "Failed to dispatch webhooks for event %s org %s",
            event_name,
            org_id,
            exc_info=True,
        )


async def _deliver_to_endpoint(
    ep: _EndpointInfo,
    event_name: str,
    org_id: int,
    data: dict,
) -> None:
    """Deliver a single event to a single endpoint with retries."""
    delivery_uuid = f"dlv_{uuid4().hex[:16]}"
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    payload = {
        "event": event_name,
        "delivery_id": delivery_uuid,
        "timestamp": timestamp,
        "org_id": org_id,
        "data": data,
    }

    payload_bytes = json.dumps(payload, separators=(",", ":")).encode()

    try:
        secret = decrypt_secret(ep.secret_encrypted)
    except Exception:
        logger.warning("Failed to decrypt secret for webhook %s", ep.webhook_uuid)
        return

    signature = compute_signature(payload_bytes, secret)

    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Event": event_name,
        "X-Webhook-Delivery": delivery_uuid,
        "X-Webhook-Signature": signature,
        # Refuse compressed responses: httpx would transparently inflate them,
        # so a small gzip bomb from a user-supplied endpoint could otherwise
        # expand to gigabytes inside the worker.
        "Accept-Encoding": "identity",
    }

    client = _get_webhook_client()

    for attempt in range(1, MAX_ATTEMPTS + 1):
        log_entry = WebhookDeliveryLog(
            webhook_id=ep.id,
            event_name=event_name,
            delivery_uuid=delivery_uuid,
            request_payload=payload,
            attempt=attempt,
            created_at=str(datetime.now()),
        )

        # Only the network call holds a slot, not the backoff sleep
        async with _delivery_semaphore:
            try:
                # SSRF guard: resolve DNS, verify all returned IPs are public,
                # then after the request verify the peer we actually connected
                # to was one of the approved IPs (defeats DNS rebinding).
                # The lookup blocks, so it runs in a thread.
                validated_ips = await asyncio.to_thread(resolve_and_validate_url, ep.url)

                # Streamed so the response body is capped as it arrives instead of
                # being buffered whole before we truncate it to 500 bytes.
                async with client.stream(
                    "POST", ep.url, content=payload_bytes, headers=headers
                ) as resp:
                    try:
                        assert_connected_peer_allowed(resp, validated_ips)
                    except SSRFBlockedError as ssrf_exc:
                        logger.warning("Webhook %s blocked by SSRF guard: %s", ep.id, ssrf_exc)
                        log_entry.success = False
                        log_entry.error_message = _SSRF_BLOCKED_MESSAGE
                    else:
                        body = await _read_capped_body(resp)
                        log_entry.response_status = resp.status_code
                        log_entry.response_body = body[:500] if body else None
                        log_entry.success = 200 <= resp.status_code < 300

            except SSRFBlockedError as e:
                logger.warning("Webhook %s blocked by SSRF guard: %s", ep.id, e)
                log_entry.success = False
                log_entry.error_message = _SSRF_BLOCKED_MESSAGE
            except Exception as e:
                log_entry.success = False
                log_entry.error_message = str(e)[:1000]

        # Short-lived session just to persist the log entry.
        async with _async_session_factory() as db_session:
            db_session.add(log_entry)
            await db_session.commit()
            success = bool(log_entry.success)

        if success:
            break

        # Retry with backoff if not the last attempt
        if attempt < MAX_ATTEMPTS:
            delay = BACKOFF_DELAYS[attempt - 1] if attempt - 1 < len(BACKOFF_DELAYS) else BACKOFF_DELAYS[-1]
            await asyncio.sleep(delay)

    # Prune old logs for this endpoint asynchronously.
    await _prune_delivery_logs(ep.id)


async def _prune_delivery_logs(webhook_id: int) -> None:
    """Keep only the most recent LOG_RETENTION_PER_ENDPOINT logs per endpoint."""
    try:
        async with _async_session_factory() as db_session:
            keep_ids = (
                select(WebhookDeliveryLog.id)
                .where(WebhookDeliveryLog.webhook_id == webhook_id)
                .order_by(col(WebhookDeliveryLog.id).desc())
                .limit(LOG_RETENTION_PER_ENDPOINT)
                .scalar_subquery()
            )
            await db_session.execute(
                delete(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == webhook_id,
                    col(WebhookDeliveryLog.id).not_in(keep_ids),
                )
            )
            await db_session.commit()
    except Exception:
        logger.warning("Failed to prune webhook delivery logs for endpoint %s", webhook_id)
