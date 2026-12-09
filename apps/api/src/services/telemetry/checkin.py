"""
Anonymous daily check-in from self-hosted installs.

Once on boot and then once a day, the API sends one small request with:

- a random-looking instance id (a hash of the first organization's uuid, so
  the real uuid never leaves the server and the id survives restarts),
- the LearnHouse version and edition (oss / ee),
- the configured frontend domain,
- how many organizations and users the install has.

Nothing about learners, courses or content is sent, and the request comes
from the server, never from a visitor's browser.

Turn it off with ``LEARNHOUSE_TELEMETRY_DISABLED=true`` (``DO_NOT_TRACK=1``
works too). It never runs on LearnHouse Cloud, in development mode or under
the test suite, and it never raises: a blocked or slow network only means the
check-in is skipped.
"""

import asyncio
import hashlib
import logging
import os
from typing import Optional
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://pixel.learnhouse.app/p.gif"
INTERVAL_SECONDS = 24 * 60 * 60
# Let startup work and rolling deploys settle before the first request.
STARTUP_DELAY_SECONDS = 60
TIMEOUT_SECONDS = 5.0

_TRUTHY = ("1", "true", "yes", "on")

_task: Optional[asyncio.Task] = None


def telemetry_disabled() -> bool:
    for name in ("LEARNHOUSE_TELEMETRY_DISABLED", "DO_NOT_TRACK"):
        if os.environ.get(name, "").strip().lower() in _TRUTHY:
            return True
    return False


def _skip_reason() -> Optional[str]:
    """Why this process should not check in, or None when it should."""
    if telemetry_disabled():
        return "disabled by LEARNHOUSE_TELEMETRY_DISABLED"
    if os.environ.get("TESTING", "").strip().lower() in _TRUTHY:
        return "test run"
    from config.config import get_learnhouse_config
    from src.core.deployment_mode import get_deployment_mode

    if get_learnhouse_config().general_config.development_mode:
        return "development mode"
    if get_deployment_mode() == "saas":
        return "LearnHouse Cloud"
    return None


def instance_id(org_uuid: str) -> str:
    return hashlib.sha256(f"learnhouse-instance:{org_uuid}".encode()).hexdigest()[:32]


async def collect() -> Optional[dict]:
    """The check-in fields, or None before the first organization exists."""
    from sqlalchemy import func
    from sqlmodel import select

    from config.config import get_learnhouse_config
    from src.core.deployment_mode import get_deployment_mode
    from src.core.events.database import _async_session_factory
    from src.core.version import get_learnhouse_version
    from src.db.organizations import Organization
    from src.db.users import User

    async with _async_session_factory() as db_session:
        first_uuid = (
            await db_session.execute(
                select(Organization.org_uuid).order_by(Organization.id).limit(1)
            )
        ).scalar()
        if not first_uuid:
            return None
        orgs = (await db_session.execute(select(func.count(Organization.id)))).scalar()
        users = (await db_session.execute(select(func.count(User.id)))).scalar()

    return {
        "id": instance_id(first_uuid),
        "v": get_learnhouse_version(),
        "m": get_deployment_mode(),
        "d": get_learnhouse_config().hosting_config.frontend_domain,
        "o": int(orgs or 0),
        "u": int(users or 0),
    }


async def send_once() -> bool:
    """One check-in. True when the server accepted it; never raises."""
    try:
        import httpx

        fields = await collect()
        if fields is None:
            return False
        url = os.environ.get("LEARNHOUSE_TELEMETRY_URL", "").strip() or DEFAULT_URL
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.get(
                f"{url}?{urlencode(fields)}",
                headers={"User-Agent": f"LearnHouse/{fields['v']}"},
            )
        return response.status_code < 400
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.debug("Instance check-in skipped: %s", exc)
        return False


async def _loop() -> None:
    await asyncio.sleep(STARTUP_DELAY_SECONDS)
    while True:
        await send_once()
        await asyncio.sleep(INTERVAL_SECONDS)


def start_scheduler() -> None:
    """Start the daily check-in. Never raises."""
    global _task
    try:
        reason = _skip_reason()
        if reason:
            logger.debug("Instance check-in off: %s", reason)
            return
        _task = asyncio.create_task(_loop())
        logger.info(
            "Anonymous instance check-in on (version, edition, domain, counts); "
            "set LEARNHOUSE_TELEMETRY_DISABLED=true to turn it off"
        )
    except Exception as exc:
        logger.debug("Instance check-in not started: %s", exc)


async def stop_scheduler() -> None:
    """Stop the daily check-in. Never raises."""
    global _task
    if _task is None:
        return
    _task.cancel()
    try:
        await _task
    except (asyncio.CancelledError, Exception):
        pass
    finally:
        _task = None
