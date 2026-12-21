from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlmodel import select

from src.db.webhooks import WebhookDeliveryLog, WebhookEndpoint
from src.services.webhooks import dispatch


class _FakeStream:
    def __init__(self, server_addr):
        self._server_addr = server_addr

    def get_extra_info(self, name):
        if name == "server_addr":
            return self._server_addr
        return None


async def _make_endpoint(db, org, admin_user, *, webhook_uuid, events, is_active=True):
    endpoint = WebhookEndpoint(
        webhook_uuid=webhook_uuid,
        org_id=org.id,
        url="https://example.com/hook",
        secret_encrypted="encrypted-secret",
        description="Webhook",
        events=events,
        is_active=is_active,
        created_by_user_id=admin_user.id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(endpoint)
    await db.commit()
    await db.refresh(endpoint)
    return endpoint


def _make_response(status_code, *, body="ok", peer=("93.184.216.34", 443)):
    request = httpx.Request("POST", "https://example.com/hook")
    return httpx.Response(
        status_code,
        content=body.encode(),
        request=request,
        extensions={"network_stream": _FakeStream(peer)},
    )


# Captured before any patching so a patched `httpx.AsyncClient` can never leak
# into the mock-transport clients built below.
_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _mock_transport_client(handler):
    """A real AsyncClient whose requests are served by ``handler``.

    Delivery streams the response (``client.stream``), so the client has to be
    a genuine httpx client rather than a mock with a ``post`` attribute.
    """
    return _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler))


def _make_fake_session_factory(db):
    """Return an async context manager factory that yields the test db session."""
    @asynccontextmanager
    async def _factory():
        yield db
    return _factory


@pytest.fixture(autouse=True)
def reset_dispatch_state():
    dispatch._background_tasks.clear()
    dispatch._webhook_client = None
    yield
    dispatch._background_tasks.clear()
    dispatch._webhook_client = None


class TestWebhookDispatchHelpers:
    @pytest.mark.asyncio
    async def test_read_capped_body_ignores_a_non_numeric_content_length(self):
        """A garbage Content-Length is a hint we cannot use, not a reason to
        drop the body; the streamed read below is what actually enforces the
        cap."""
        response = httpx.Response(
            200, headers={"content-length": "not-a-number"}, content=b"payload"
        )

        assert await dispatch._read_capped_body(response) == "payload"

    @pytest.mark.asyncio
    async def test_read_capped_body_skips_a_body_that_declares_itself_too_large(self):
        response = httpx.Response(
            200,
            headers={"content-length": str(dispatch.MAX_RESPONSE_BYTES + 1)},
            content=b"payload",
        )

        assert await dispatch._read_capped_body(response) == ""

    @pytest.mark.asyncio
    async def test_read_capped_body_unpacks_no_more_than_it_keeps(self):
        import gzip
        import tracemalloc

        bomb = gzip.compress(b"a" * (40 * 1024 * 1024))
        response = httpx.Response(200, headers={"content-encoding": "gzip"}, stream=httpx.ByteStream(bomb))
        tracemalloc.start()
        try:
            body = await dispatch._read_capped_body(response)
            assert tracemalloc.get_traced_memory()[1] < 2 * 1024 * 1024
        finally:
            tracemalloc.stop()
        assert body and set(body) == {"a"}

    @pytest.mark.asyncio
    async def test_a_body_that_cannot_be_unpacked_still_counts_as_answered(self):
        """The endpoint got the event: failing here would send it again."""
        for encoding in ("br", "gzip"):
            response = httpx.Response(200, headers={"content-encoding": encoding}, stream=httpx.ByteStream(b"payload"))
            assert await dispatch._read_capped_body(response) == ""

    @pytest.mark.asyncio
    async def test_get_webhook_client_is_singleton_and_close_resets(self):
        fake_client = MagicMock()
        fake_client.aclose = AsyncMock()

        with patch(
            "src.services.webhooks.dispatch.httpx.AsyncClient",
            return_value=fake_client,
        ) as mock_client_cls:
            first = dispatch._get_webhook_client()
            second = dispatch._get_webhook_client()

            assert first is fake_client
            assert second is fake_client
            mock_client_cls.assert_called_once_with(
                transport=ANY,
                timeout=10.0,
                follow_redirects=False,
                headers={"User-Agent": "LearnHouse-Webhooks/1.0"},
            )

            await dispatch.close_webhook_client()

        fake_client.aclose.assert_awaited_once()
        assert dispatch._webhook_client is None

    @pytest.mark.asyncio
    async def test_dispatch_webhooks_schedules_background_task(self):
        task = MagicMock()
        scheduled = {}

        def fake_create_task(coro):
            scheduled["coro"] = coro
            coro.close()
            return task

        with patch(
            "src.services.webhooks.dispatch.validate_event_data",
        ) as mock_validate, patch(
            "src.services.webhooks.dispatch.asyncio.create_task",
            side_effect=fake_create_task,
        ) as mock_create:
            await dispatch.dispatch_webhooks(
                "course_created",
                1,
                {"course_uuid": "course_123"},
                [1, 2],
            )

        mock_validate.assert_called_once_with(
            "course_created",
            {"course_uuid": "course_123"},
        )
        mock_create.assert_called_once()
        assert "coro" in scheduled
        # Two callbacks: one to discard the task from the tracking set,
        # one to log unexpected exceptions.
        assert task.add_done_callback.call_count == 2
        assert task in dispatch._background_tasks

    @pytest.mark.asyncio
    async def test_deliver_webhooks_filters_by_org_and_event(
        self,
        db,
        org,
        other_org,
        admin_user,
    ):
        matching = await _make_endpoint(
            db,
            org,
            admin_user,
            webhook_uuid="match",
            events=["course_created"],
        )
        await _make_endpoint(
            db,
            org,
            admin_user,
            webhook_uuid="skip-event",
            events=["user_signed_up"],
        )
        await _make_endpoint(
            db,
            other_org,
            admin_user,
            webhook_uuid="skip-org",
            events=["course_created"],
        )

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch._deliver_to_endpoint",
            new_callable=AsyncMock,
        ) as mock_deliver:
            await dispatch._deliver_webhooks(
                "course_created",
                org.id,
                {"course_uuid": "course_123"},
                None,
            )

        mock_deliver.assert_awaited_once()
        delivered = mock_deliver.await_args.args[0]
        assert delivered.webhook_uuid == matching.webhook_uuid

    @pytest.mark.asyncio
    async def test_deliver_webhooks_filters_by_requested_ids(self, db, org, admin_user):
        selected = await _make_endpoint(
            db,
            org,
            admin_user,
            webhook_uuid="selected",
            events=["user_signed_up"],
        )
        skipped = await _make_endpoint(
            db,
            org,
            admin_user,
            webhook_uuid="skipped",
            events=["course_created"],
            is_active=False,
        )

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch._deliver_to_endpoint",
            new_callable=AsyncMock,
        ) as mock_deliver:
            await dispatch._deliver_webhooks(
                "course_created",
                org.id,
                {"course_uuid": "course_123"},
                [selected.id, skipped.id],
            )

        mock_deliver.assert_awaited_once()
        delivered = mock_deliver.await_args.args[0]
        assert delivered.webhook_uuid == selected.webhook_uuid

    @pytest.mark.asyncio
    async def test_deliver_webhooks_logs_error_on_delivery_failure(self, db, org, admin_user):
        await _make_endpoint(db, org, admin_user, webhook_uuid="fail-ep", events=["course_created"])
        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch._deliver_to_endpoint",
            new_callable=AsyncMock,
            side_effect=RuntimeError("delivery failed"),
        ), patch("src.services.webhooks.dispatch.logger.error") as mock_error:
            await dispatch._deliver_webhooks("course_created", org.id, {}, None)
        mock_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_a_slow_endpoint_does_not_hold_back_the_others(self, db, org, admin_user):
        import asyncio

        await _make_endpoint(db, org, admin_user, webhook_uuid="slow", events=["course_created"])
        await _make_endpoint(db, org, admin_user, webhook_uuid="fast", events=["course_created"])
        fast_done = asyncio.Event()
        failures = []

        async def deliver(ep, *args):
            if ep.webhook_uuid == "slow":
                # Waits on the other endpoint: deadlocks if delivery is serial.
                try:
                    await asyncio.wait_for(fast_done.wait(), timeout=2)
                except asyncio.TimeoutError:
                    failures.append("fast endpoint waited for the slow one")
                raise RuntimeError("slow endpoint gave up")
            fast_done.set()

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch._deliver_to_endpoint", side_effect=deliver,
        ), patch("src.services.webhooks.dispatch.logger.error") as mock_error:
            await dispatch._deliver_webhooks("course_created", org.id, {}, None)

        assert failures == []
        assert fast_done.is_set()
        mock_error.assert_called_once()

    @pytest.mark.asyncio
    async def test_deliver_webhooks_logs_warning_on_session_failure(self):
        broken_factory = MagicMock(side_effect=RuntimeError("boom"))

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            broken_factory,
        ), patch("src.services.webhooks.dispatch.logger.warning") as mock_warning:
            await dispatch._deliver_webhooks(
                "course_created",
                1,
                {"course_uuid": "course_123"},
                None,
            )

        mock_warning.assert_called_once()

    @pytest.mark.asyncio
    async def test_deliver_to_endpoint_retries_and_persists_logs(
        self,
        db,
    ):
        endpoint = dispatch._EndpointInfo(
            id=1,
            webhook_uuid="webhook_1",
            url="https://example.com/hook",
            secret_encrypted="encrypted-secret",
            events=["course_created"],
        )
        attempts = []

        def handler(request):
            attempts.append(request)
            if len(attempts) == 1:
                return httpx.Response(500, content=b"first failure")
            return httpx.Response(200, content=b"second success")

        client = _mock_transport_client(handler)

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch.decrypt_secret",
            return_value="plaintext-secret",
        ), patch(
            "src.services.webhooks.dispatch.compute_signature",
            return_value="sha256=test",
        ), patch(
            "src.services.webhooks.dispatch.resolve_and_validate_url",
            return_value={"93.184.216.34"},
        ), patch(
            "src.services.webhooks.dispatch.assert_connected_peer_allowed",
        ), patch(
            "src.services.webhooks.dispatch._get_webhook_client",
            return_value=client,
        ), patch(
            "src.services.webhooks.dispatch._prune_delivery_logs",
            new_callable=AsyncMock,
        ) as mock_prune, patch(
            "src.services.webhooks.dispatch.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            await dispatch._deliver_to_endpoint(
                endpoint,
                "course_created",
                42,
                {"course_uuid": "course_123"},
            )

        await client.aclose()

        assert len(attempts) == 2
        mock_sleep.assert_awaited_once_with(1)
        mock_prune.assert_awaited_once_with(endpoint.id)

        logs = (
            await db.execute(
                select(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == endpoint.id
                ).order_by(WebhookDeliveryLog.attempt)
            )
        ).scalars().all()
        assert [log.attempt for log in logs] == [1, 2]
        assert logs[0].success is False
        assert logs[0].response_status == 500
        assert logs[0].response_body == "first failure"
        assert logs[1].success is True
        assert logs[1].response_status == 200
        assert logs[1].response_body == "second success"

    @pytest.mark.asyncio
    async def test_deliver_to_endpoint_handles_decrypt_and_ssrf_failures(
        self,
        db,
    ):
        decrypt_endpoint = dispatch._EndpointInfo(
            id=11,
            webhook_uuid="decrypt_fail",
            url="https://example.com/hook",
            secret_encrypted="encrypted-secret",
            events=["course_created"],
        )
        ssrf_endpoint = dispatch._EndpointInfo(
            id=12,
            webhook_uuid="ssrf_fail",
            url="https://example.com/hook",
            secret_encrypted="encrypted-secret",
            events=["course_created"],
        )
        attempts = []

        def handler(request):
            attempts.append(request)
            return httpx.Response(200, content=b"ok")

        client = _mock_transport_client(handler)

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch.decrypt_secret",
            side_effect=[RuntimeError("no secret"), "plaintext-secret"],
        ), patch(
            "src.services.webhooks.dispatch.compute_signature",
            return_value="sha256=test",
        ), patch(
            "src.services.webhooks.dispatch.resolve_and_validate_url",
            return_value={"93.184.216.34"},
        ), patch(
            "src.services.webhooks.dispatch.assert_connected_peer_allowed",
            side_effect=dispatch.SSRFBlockedError("dns rebinding detected"),
        ), patch(
            "src.services.webhooks.dispatch._get_webhook_client",
            return_value=client,
        ), patch(
            "src.services.webhooks.dispatch._prune_delivery_logs",
            new_callable=AsyncMock,
        ), patch(
            "src.services.webhooks.dispatch.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatch._deliver_to_endpoint(
                decrypt_endpoint,
                "course_created",
                42,
                {"course_uuid": "course_123"},
            )
            await dispatch._deliver_to_endpoint(
                ssrf_endpoint,
                "course_created",
                42,
                {"course_uuid": "course_123"},
            )

        await client.aclose()

        # No request at all for the endpoint whose secret would not decrypt;
        # three (retried) requests for the one blocked by the peer check.
        assert len(attempts) == 3

        decrypt_logs = (
            await db.execute(
                select(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == decrypt_endpoint.id
                )
            )
        ).scalars().all()
        assert decrypt_logs == []

        ssrf_logs = (
            await db.execute(
                select(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == ssrf_endpoint.id
                ).order_by(WebhookDeliveryLog.attempt)
            )
        ).scalars().all()
        assert len(ssrf_logs) == 3
        assert all(log.success is False for log in ssrf_logs)
        assert all(log.error_message == dispatch._SSRF_BLOCKED_MESSAGE for log in ssrf_logs)

    @pytest.mark.asyncio
    async def test_deliver_to_endpoint_handles_ssrf_resolution_failure(self, db):
        endpoint = dispatch._EndpointInfo(
            id=13,
            webhook_uuid="resolve_fail",
            url="https://example.com/hook",
            secret_encrypted="encrypted-secret",
            events=["course_created"],
        )
        client = MagicMock()
        client.post = AsyncMock(return_value=_make_response(200, body="ok"))

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch.decrypt_secret",
            return_value="plaintext-secret",
        ), patch(
            "src.services.webhooks.dispatch.compute_signature",
            return_value="sha256=test",
        ), patch(
            "src.services.webhooks.dispatch.resolve_and_validate_url",
            side_effect=dispatch.SSRFBlockedError("blocked hostname"),
        ), patch(
            "src.services.webhooks.dispatch._get_webhook_client",
            return_value=client,
        ), patch(
            "src.services.webhooks.dispatch._prune_delivery_logs",
            new_callable=AsyncMock,
        ), patch(
            "src.services.webhooks.dispatch.asyncio.sleep",
            new_callable=AsyncMock,
        ):
            await dispatch._deliver_to_endpoint(
                endpoint,
                "course_created",
                42,
                {"course_uuid": "course_123"},
            )

        assert client.post.await_count == 0
        logs = (
            await db.execute(
                select(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == endpoint.id
                ).order_by(WebhookDeliveryLog.attempt)
            )
        ).scalars().all()
        assert len(logs) == 3
        assert all(log.success is False for log in logs)
        assert all(log.error_message == dispatch._SSRF_BLOCKED_MESSAGE for log in logs)

    @pytest.mark.asyncio
    async def test_deliver_to_endpoint_handles_generic_exception(self, db):
        endpoint = dispatch._EndpointInfo(
            id=21,
            webhook_uuid="network_fail",
            url="https://example.com/hook",
            secret_encrypted="encrypted-secret",
            events=["course_created"],
        )
        attempts = []

        def handler(request):
            attempts.append(request)
            raise RuntimeError("socket closed")

        client = _mock_transport_client(handler)

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ), patch(
            "src.services.webhooks.dispatch.decrypt_secret",
            return_value="plaintext-secret",
        ), patch(
            "src.services.webhooks.dispatch.compute_signature",
            return_value="sha256=test",
        ), patch(
            "src.services.webhooks.dispatch.resolve_and_validate_url",
            return_value={"93.184.216.34"},
        ), patch(
            "src.services.webhooks.dispatch._get_webhook_client",
            return_value=client,
        ), patch(
            "src.services.webhooks.dispatch._prune_delivery_logs",
            new_callable=AsyncMock,
        ), patch(
            "src.services.webhooks.dispatch.asyncio.sleep",
            new_callable=AsyncMock,
        ) as mock_sleep:
            await dispatch._deliver_to_endpoint(
                endpoint,
                "course_created",
                42,
                {"course_uuid": "course_123"},
            )

        await client.aclose()

        assert len(attempts) == 3
        assert mock_sleep.await_count == 2

        logs = (
            await db.execute(
                select(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == endpoint.id
                ).order_by(WebhookDeliveryLog.attempt)
            )
        ).scalars().all()
        assert len(logs) == 3
        assert all(log.success is False for log in logs)
        assert logs[0].error_message == "socket closed"

    @pytest.mark.asyncio
    async def test_prune_delivery_logs_keeps_recent_rows(self, db):
        webhook_id = 31
        # Insert LOG_RETENTION_PER_ENDPOINT + 1 rows so pruning actually fires.
        for i in range(dispatch.LOG_RETENTION_PER_ENDPOINT + 1):
            row = WebhookDeliveryLog(
                webhook_id=webhook_id,
                event_name="course_created",
                delivery_uuid=f"delivery-{i}",
                request_payload={"message": "ok"},
                response_status=200,
                response_body="ok",
                success=True,
                attempt=1,
                created_at=str(datetime.now()),
            )
            db.add(row)
        await db.commit()

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ):
            await dispatch._prune_delivery_logs(webhook_id)

        remaining = (
            await db.execute(
                select(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == webhook_id
                )
            )
        ).scalars().all()
        assert len(remaining) == dispatch.LOG_RETENTION_PER_ENDPOINT

    @pytest.mark.asyncio
    async def test_prune_delivery_logs_noop_when_below_retention(self, db):
        webhook_id = 32
        row = WebhookDeliveryLog(
            webhook_id=webhook_id,
            event_name="course_created",
            delivery_uuid="delivery-1",
            request_payload={"message": "ok"},
            response_status=200,
            response_body="ok",
            success=True,
            attempt=1,
            created_at=str(datetime.now()),
        )
        db.add(row)
        await db.commit()

        with patch(
            "src.services.webhooks.dispatch._async_session_factory",
            _make_fake_session_factory(db),
        ):
            await dispatch._prune_delivery_logs(webhook_id)

        remaining = (
            await db.execute(
                select(WebhookDeliveryLog).where(
                    WebhookDeliveryLog.webhook_id == webhook_id
                )
            )
        ).scalars().all()
        assert len(remaining) == 1


@pytest.mark.asyncio
async def test_deliver_webhooks_stops_once_the_plan_lapses(db, org, admin_user):
    await _make_endpoint(db, org, admin_user, webhook_uuid="lapsed", events=["course_created"])

    with patch(
        "src.services.webhooks.dispatch._async_session_factory",
        _make_fake_session_factory(db),
    ), patch.object(
        dispatch, "_org_plan_includes_webhooks", new=AsyncMock(return_value=False)
    ), patch(
        "src.services.webhooks.dispatch._deliver_to_endpoint", new_callable=AsyncMock,
    ) as mock_deliver:
        await dispatch._deliver_webhooks("course_created", org.id, {}, None)

    mock_deliver.assert_not_awaited()


@pytest.mark.asyncio
async def test_plan_lookup_error_keeps_delivering(db, org):
    # Only a definite "not entitled" stops delivery; a broken lookup does not.
    with patch(
        "src.security.features_utils.plan_check.check_org_plan",
        new=AsyncMock(side_effect=RuntimeError("db down")),
    ), patch.object(dispatch.logger, "warning") as warning:
        assert await dispatch._org_plan_includes_webhooks(org.id, db) is True
    assert warning.call_count == 1
