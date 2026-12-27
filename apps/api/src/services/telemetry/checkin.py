"""
Anonymous daily check-in from self-hosted installs.

Once on boot and then once a day, the API sends one small request with:

- a random-looking instance id (a hash of the first organization's uuid, so
  the real uuid never leaves the server and the id survives restarts),
- the LearnHouse version and edition (oss / ee) and the frontend domain,
- totals: organizations, users (active in the last day / week / month, new,
  verified, with MFA, by signup method), courses, chapters, activities (by
  type), course languages and translations, enrollments, completions,
  certificates, assignments and submissions, and how many paths, communities,
  discussions, podcasts, user groups, landing pages, custom domains, API
  tokens, webhooks, custom roles, LearnBots, MCP clients and media items the
  install has, plus 30-day volumes for messages, invitations, AI requests and
  code submissions,
- which optional services are configured (AI and its provider, S3 storage,
  email, Redis, Stripe, MCP, code execution, Sentry, HLS) and how it runs
  (Kubernetes / Docker / bare, CPU architecture, cores and memory, OS, Python
  version, uptime in hours, database engine, version and size, tenancy), and
  the install's age in days,
- whether the shipped code was edited: how many of the "Made with LearnHouse"
  badge and copyright files differ from the released ones, and a short checksum
  of the API and web source, to compare installs of one version. No file names
  and no code.

Only counts and switches: no names, emails, titles or content, and the
request comes from the server, never from a visitor's browser.

Turn it off with ``LEARNHOUSE_TELEMETRY_DISABLED=true`` (``DO_NOT_TRACK=1``
works too). It never runs on LearnHouse Cloud, in development mode or under
the test suite, and it never raises: a blocked or slow network only means the
check-in is skipped.
"""

import asyncio
import hashlib
import json
import logging
import os
import platform
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

DEFAULT_URL = "https://pixel.learnhouse.app/p.gif"
INTERVAL_SECONDS = 24 * 60 * 60
# Let startup work and rolling deploys settle before the first request.
STARTUP_DELAY_SECONDS = 60
TIMEOUT_SECONDS = 5.0

_TRUTHY = ("1", "true", "yes", "on")

# apps/api, and the web app next to it in the repository and in the image.
_API_DIR = Path(__file__).resolve().parents[3]
# Written by apps/web/scripts/attribution.js when the web app is built.
_WEB_REPORT = _API_DIR.parent / "web" / "public" / "attribution.json"

_task: Optional[asyncio.Task] = None
# Process start, for the uptime field (how often installs restart).
_STARTED = time.time()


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


def _model(module: str, name: str) -> Any:
    """A table model by import path, imported only when a metric needs it."""
    import importlib

    return getattr(importlib.import_module(module), name)


async def _count(db_session, stmt) -> Optional[int]:
    """One total, or None if this database cannot answer it (old schema).

    ``stmt`` may be a callable that builds the statement, so a model that
    fails to import only drops its own metric.
    """
    try:
        if callable(stmt):
            stmt = stmt()
        async with db_session.begin_nested():
            return int((await db_session.execute(stmt)).scalar() or 0)
    except Exception:
        return None


_GROUP_KEY = re.compile(r"[a-z0-9_-]{1,24}")


def _group_key(raw: Any) -> str:
    value = getattr(raw, "value", raw)
    key = str(value if value is not None else "unknown").strip().lower()
    key = key.removeprefix("type_")
    return key if _GROUP_KEY.fullmatch(key) else "other"


async def _groups(db_session, stmt, limit: int = 12) -> Optional[str]:
    """Counts per value as ``key:n,key:n`` (largest first), or None on error."""
    try:
        if callable(stmt):
            stmt = stmt()
        async with db_session.begin_nested():
            rows = (await db_session.execute(stmt)).all()
    except Exception:
        return None
    merged: dict[str, int] = {}
    for key, n in rows:
        k = _group_key(key)
        merged[k] = merged.get(k, 0) + int(n or 0)
    top = sorted(merged.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return ",".join(f"{k}:{n}" for k, n in top if n > 0)


def _metrics(now: datetime) -> tuple[dict, dict]:
    """Totals (key -> statement builder) and grouped counts, all aggregate."""
    from sqlalchemy import func, text
    from sqlmodel import select

    since = (now - timedelta(days=30)).date().isoformat()
    since_dt = now - timedelta(days=30)  # both datetime columns are timestamptz
    today = now.date()

    def count(module: str, name: str, where=None):
        def build():
            model = _model(module, name)
            stmt = select(func.count(model.id))
            return stmt.where(where(model)) if where else stmt
        return build

    def active_users(days: int):
        def build():
            day = _model("src.db.user_activity", "UserActivityDay")
            return select(func.count(func.distinct(day.user_id))).where(
                day.activity_date > today - timedelta(days=days)
            )
        return build

    def ai_requests():
        event = _model("src.db.ai_usage", "AIUsageEvent")
        return select(func.coalesce(func.sum(event.requests), 0)).where(event.created_at >= since_dt)

    def grouped(module: str, name: str, column: str):
        def build():
            model = _model(module, name)
            col = getattr(model, column)
            return select(col, func.count(model.id)).group_by(col)
        return build

    u, c, a = "src.db.users", "src.db.courses.courses", "src.db.courses.activities"
    tr, asg = "src.db.trail_runs", "src.db.courses.assignments"
    totals = {
        # people
        "o": count("src.db.organizations", "Organization"),
        "u": count(u, "User"),
        "au": count(u, "User", lambda m: m.last_login_at >= since),
        "nu": count(u, "User", lambda m: m.creation_date >= since),
        "dau": active_users(1),
        "wau": active_users(7),
        "mau": active_users(30),
        "ver": count(u, "User", lambda m: m.email_verified == True),  # noqa: E712
        "mfa": count("src.db.user_mfa", "UserMFA", lambda m: m.confirmed_at.is_not(None)),
        # content
        "c": count(c, "Course"),
        "cp": count(c, "Course", lambda m: m.published == True),  # noqa: E712
        "c30": count(c, "Course", lambda m: m.creation_date >= since),
        "ch": count("src.db.courses.chapters", "Chapter"),
        "a": count(a, "Activity"),
        "a30": count(a, "Activity", lambda m: m.creation_date >= since),
        "tr": count("src.db.courses.translations", "CourseTranslation"),
        "med": count("src.db.media.media", "Media"),
        # learning
        "e": count(tr, "TrailRun"),
        "e30": count(tr, "TrailRun", lambda m: m.creation_date >= since),
        "ec": count(tr, "TrailRun", lambda m: m.status == _model(tr, "StatusEnum").STATUS_COMPLETED),
        "cert": count("src.db.courses.certifications", "CertificateUser"),
        "crt": count("src.db.courses.certifications", "Certifications"),
        "asg": count(asg, "Assignment"),
        "sub30": count(asg, "AssignmentUserSubmission", lambda m: m.creation_date >= since),
        "code30": count("src.db.code_submissions", "CodeSubmission", lambda m: m.created_at >= since),
        "note": count("src.db.learner_notes", "LearnerNote"),
        # product features
        "path": count("src.db.paths", "Path"),
        "pe": count("src.db.paths", "PathEnrollment"),
        "com": count("src.db.communities.communities", "Community"),
        "dis": count("src.db.communities.discussions", "Discussion"),
        "dis30": count("src.db.communities.discussions", "Discussion", lambda m: m.creation_date >= since),
        "pod": count("src.db.podcasts.podcasts", "Podcast"),
        "ep": count("src.db.podcasts.episodes", "PodcastEpisode"),
        "ug": count("src.db.usergroups", "UserGroup"),
        "lp": count("src.db.landing_pages", "LandingPage"),
        "cd": count("src.db.custom_domains", "CustomDomain"),
        "tok": count("src.db.api_tokens", "APIToken"),
        "wh": count("src.db.webhooks", "WebhookEndpoint"),
        "role": count("src.db.roles", "Role", lambda m: m.org_id.is_not(None)),
        "inv30": count("src.db.org_invitations", "OrgInvitation", lambda m: m.created_at >= since_dt),
        "msg30": count("src.db.messaging", "Message", lambda m: m.creation_date >= since),
        "bot": count("src.db.messaging", "Agent"),
        "mcp": count("src.db.mcp_oauth", "MCPOAuthClient"),
        "ai30": ai_requests,
        # server
        "dbsz": lambda: text("SELECT pg_database_size(current_database()) / 1048576"),
    }
    groups = {
        "sm": grouped(u, "User", "signup_method"),
        "at": grouped(a, "Activity", "activity_type"),
        "cl": grouped(c, "Course", "default_locale"),
    }
    return totals, groups


def _memory_gb() -> int:
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**3)
    except (ValueError, OSError, AttributeError):
        return 0


def _api_checksum(api_dir: Path) -> str:
    """Eight characters that change when any API source file does."""
    files = [api_dir / "app.py", *(api_dir / "config").rglob("*.py"), *(api_dir / "src").rglob("*.py")]
    digest = hashlib.sha256()
    for name, path in sorted((path.relative_to(api_dir).as_posix(), path) for path in files):
        if name.startswith("src/tests/"):
            continue
        content = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        digest.update(f"{name}\0{content}\n".encode())
    return digest.hexdigest()[:8]


def _code_state(api_dir: Path = _API_DIR, web_report: Path = _WEB_REPORT) -> dict:
    """Whether the shipped code was edited: ``mod`` (changed badge and copyright
    files) and ``fp`` (API and web source checksums). A part that cannot be read
    is left out."""
    api = web = ""
    state: dict = {}
    try:
        api = _api_checksum(api_dir)
    except OSError:
        pass
    try:
        report = json.loads(web_report.read_text())
        state["mod"] = max(0, int(report["changed"]))
        web = str(report["source"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not re.fullmatch(r"[0-9a-f]{8}", web):
        web = ""
    if api or web:
        state["fp"] = f"{api}-{web}"
    return state


async def collect() -> Optional[dict]:
    """The check-in fields, or None before the first organization exists."""
    from sqlalchemy import func
    from sqlmodel import select

    from config.config import get_learnhouse_config
    from src.core.deployment_mode import get_deployment_mode
    from src.core.events.database import _async_session_factory
    from src.core.version import get_learnhouse_version
    from src.db.organizations import Organization

    now = datetime.now(timezone.utc)
    totals, groups = _metrics(now)

    async with _async_session_factory() as db_session:
        first_uuid = (
            await db_session.execute(
                select(Organization.org_uuid).order_by(Organization.id).limit(1)
            )
        ).scalar()
        if not first_uuid:
            return None
        counts = {key: await _count(db_session, stmt) for key, stmt in totals.items()}
        grouped = {key: await _groups(db_session, stmt) for key, stmt in groups.items()}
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
        **{key: value for key, value in grouped.items() if value},
        "age": _age_days(first_created, now.date()),
        "t": config.hosting_config.tenancy,
        "rt": _runtime(),
        "arch": platform.machine().lower(),
        "cpu": os.cpu_count() or 0,
        "mem": _memory_gb(),
        "up": int((time.time() - _STARTED) // 3600),
        "py": ".".join(platform.python_version_tuple()[:2]),
        "os": platform.system().lower(),
        "db": db_label,
        "f": ",".join(_features(config)),
        **await asyncio.to_thread(_code_state),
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
            "services, code checksum); "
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
