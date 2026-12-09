"""
Anonymous daily check-in from self-hosted installs.

Once on boot and then once a day, the API sends one small request with:

- a random-looking instance id (a hash of the first organization's uuid, so
  the real uuid never leaves the server and the id survives restarts),
- the LearnHouse version and edition (oss / ee) and the frontend domain,
- totals: organizations, users, users active or new in the last 30 days,
  courses (and how many are published), activities, enrollments (all time and
  last 30 days), completions, certificates, and the install's age in days,
- which optional services are configured (AI and its provider, S3 storage,
  email, Redis, Stripe, MCP, code execution, Sentry, HLS) and how it runs
  (Kubernetes / Docker / bare, CPU architecture and count, database, tenancy).

Only counts and switches: no names, emails, titles or content, and the
request comes from the server, never from a visitor's browser.

Turn it off with ``LEARNHOUSE_TELEMETRY_DISABLED=true`` (``DO_NOT_TRACK=1``
works too). It never runs on LearnHouse Cloud, in development mode or under
the test suite, and it never raises: a blocked or slow network only means the
check-in is skipped.
"""

import asyncio
import hashlib
import logging
import os
import platform
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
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


def _features(config: Any) -> list[str]:
    """Optional services this install has configured, as short names."""
    features: list[str] = []
    ai = getattr(config, "ai_config", None)
    if ai is not None and ai.is_ai_enabled and (ai.api_key or ai.gemini_api_key or ai.base_url):
        features.append("ai")
    hosting = config.hosting_config
    if hosting.content_delivery.type == "s3api":
        features.append("s3")
    mail = config.mailing_config
    if (mail.email_provider == "resend" and mail.resend_api_key) or (
        mail.email_provider == "smtp" and mail.smtp_host
    ):
        features.append(f"email-{mail.email_provider}")
    if config.redis_config.redis_connection_string:
        features.append("redis")
    if config.payments_config.stripe.stripe_secret_key:
        features.append("stripe")
    if getattr(config, "mcp_config", None) is not None and config.mcp_config.enabled:
        features.append("mcp")
    if config.judge0_config is not None and config.judge0_config.api_url:
        features.append("code")
    if config.general_config.sentry_config.dsn:
        features.append("sentry")
    if os.environ.get("LEARNHOUSE_HLS_ENABLED", "").strip().lower() in _TRUTHY:
        features.append("hls")
    return features


def _ai_provider(config: Any) -> str:
    ai = getattr(config, "ai_config", None)
    provider = (getattr(ai, "provider", None) or "").strip().lower()
    return provider if re.fullmatch(r"[a-z0-9-]{1,24}", provider) else ""


def _runtime() -> str:
    if os.environ.get("KUBERNETES_SERVICE_HOST"):
        return "k8s"
    if os.path.exists("/.dockerenv"):
        return "docker"
    return "bare"


def _age_days(created: Optional[str], today: date) -> int:
    try:
        return max(0, (today - date.fromisoformat(str(created)[:10])).days)
    except ValueError:
        return 0


def _db_label(dialect: Any) -> str:
    version = getattr(dialect, "server_version_info", None) or ()
    return f"{dialect.name}-{version[0]}" if version else dialect.name


async def _count(db_session, stmt) -> Optional[int]:
    """One total, or None if this database cannot answer it (old schema)."""
    try:
        async with db_session.begin_nested():
            return int((await db_session.execute(stmt)).scalar() or 0)
    except Exception:
        return None


async def collect() -> Optional[dict]:
    """The check-in fields, or None before the first organization exists."""
    from sqlalchemy import func
    from sqlmodel import select

    from config.config import get_learnhouse_config
    from src.core.deployment_mode import get_deployment_mode
    from src.core.events.database import _async_session_factory
    from src.core.version import get_learnhouse_version
    from src.db.courses.activities import Activity
    from src.db.courses.certifications import CertificateUser
    from src.db.courses.courses import Course
    from src.db.organizations import Organization
    from src.db.trail_runs import StatusEnum, TrailRun
    from src.db.users import User

    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=30)).date().isoformat()
    totals = {
        "o": select(func.count(Organization.id)),
        "u": select(func.count(User.id)),
        "au": select(func.count(User.id)).where(User.last_login_at >= since),
        "nu": select(func.count(User.id)).where(User.creation_date >= since),
        "c": select(func.count(Course.id)),
        "cp": select(func.count(Course.id)).where(Course.published == True),  # noqa: E712
        "a": select(func.count(Activity.id)),
        "e": select(func.count(TrailRun.id)),
        "e30": select(func.count(TrailRun.id)).where(TrailRun.creation_date >= since),
        "ec": select(func.count(TrailRun.id)).where(
            TrailRun.status == StatusEnum.STATUS_COMPLETED
        ),
        "cert": select(func.count(CertificateUser.id)),
    }

    async with _async_session_factory() as db_session:
        first_uuid = (
            await db_session.execute(
                select(Organization.org_uuid).order_by(Organization.id).limit(1)
            )
        ).scalar()
        if not first_uuid:
            return None
        counts = {key: await _count(db_session, stmt) for key, stmt in totals.items()}
        first_created = (
            await db_session.execute(select(func.min(Organization.creation_date)))
        ).scalar()
        db_label = _db_label((await db_session.connection()).dialect)

    config = get_learnhouse_config()
    fields = {
        "id": instance_id(first_uuid),
        "v": get_learnhouse_version(),
        "m": get_deployment_mode(),
        "d": config.hosting_config.frontend_domain,
        **{key: value for key, value in counts.items() if value is not None},
        "age": _age_days(first_created, now.date()),
        "t": config.hosting_config.tenancy,
        "rt": _runtime(),
        "arch": platform.machine().lower(),
        "cpu": os.cpu_count() or 0,
        "db": db_label,
        "f": ",".join(_features(config)),
    }
    if "ai" in fields["f"].split(","):
        fields["aip"] = _ai_provider(config)
    return fields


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
            "Anonymous instance check-in on (version, domain, totals, configured "
            "services); "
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
