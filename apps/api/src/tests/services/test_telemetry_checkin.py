"""The anonymous instance check-in: what it sends, when it stays off, and that it never raises."""

import asyncio
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from src.services.telemetry import checkin


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("LEARNHOUSE_TELEMETRY_DISABLED", "DO_NOT_TRACK", "LEARNHOUSE_TELEMETRY_URL"):
        monkeypatch.delenv(name, raising=False)
    checkin._task = None
    yield
    checkin._task = None


def _config(development_mode=False, frontend_domain="learn.example.com", everything=False):
    """A config with every optional service off, or all of them on."""
    on = everything
    return SimpleNamespace(
        general_config=SimpleNamespace(
            development_mode=development_mode,
            sentry_config=SimpleNamespace(dsn="https://dsn" if on else None),
        ),
        hosting_config=SimpleNamespace(
            frontend_domain=frontend_domain,
            tenancy="multi" if on else "single",
            content_delivery=SimpleNamespace(type="s3api" if on else "filesystem"),
        ),
        ai_config=SimpleNamespace(
            is_ai_enabled=on, api_key="k" if on else None, gemini_api_key=None, base_url=None,
            provider="openai" if on else None,
        ),
        mailing_config=SimpleNamespace(
            email_provider="smtp" if on else "resend", resend_api_key=None,
            smtp_host="smtp.example.com" if on else None,
        ),
        redis_config=SimpleNamespace(redis_connection_string="redis://r" if on else None),
        payments_config=SimpleNamespace(stripe=SimpleNamespace(stripe_secret_key="sk" if on else None)),
        mcp_config=SimpleNamespace(enabled=on),
        judge0_config=SimpleNamespace(api_url="http://judge0") if on else None,
    )


def _self_hosted(monkeypatch, mode="oss", development_mode=False, everything=False):
    """Pretend this is a real self-hosted install, not the test run."""
    monkeypatch.delenv("TESTING", raising=False)
    cfg = _config(development_mode, everything=everything)
    monkeypatch.setattr("config.config.get_learnhouse_config", lambda: cfg)
    monkeypatch.setattr("src.core.deployment_mode.get_deployment_mode", lambda: mode)


@pytest.mark.parametrize("name", ["LEARNHOUSE_TELEMETRY_DISABLED", "DO_NOT_TRACK"])
@pytest.mark.parametrize("value", ["1", "true", "YES", " on "])
def test_disabled_by_either_variable(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert checkin.telemetry_disabled() is True


def test_not_disabled_by_default_or_falsy_values(monkeypatch):
    assert checkin.telemetry_disabled() is False
    monkeypatch.setenv("LEARNHOUSE_TELEMETRY_DISABLED", "false")
    monkeypatch.setenv("DO_NOT_TRACK", "0")
    assert checkin.telemetry_disabled() is False


def test_skip_reasons(monkeypatch):
    monkeypatch.setenv("LEARNHOUSE_TELEMETRY_DISABLED", "1")
    assert "disabled" in checkin._skip_reason()
    monkeypatch.delenv("LEARNHOUSE_TELEMETRY_DISABLED")

    # The suite itself sets TESTING=true.
    assert checkin._skip_reason() == "test run"

    _self_hosted(monkeypatch, development_mode=True)
    assert checkin._skip_reason() == "development mode"

    _self_hosted(monkeypatch, mode="saas")
    assert checkin._skip_reason() == "LearnHouse Cloud"

    _self_hosted(monkeypatch, mode="ee")
    assert checkin._skip_reason() is None
    _self_hosted(monkeypatch, mode="oss")
    assert checkin._skip_reason() is None


def test_instance_id_is_stable_and_hides_the_uuid():
    first = checkin.instance_id("org_abc")
    assert first == checkin.instance_id("org_abc")
    assert first != checkin.instance_id("org_abd")
    assert len(first) == 32 and "org_abc" not in first


@pytest.fixture
def session_factory(engine, monkeypatch):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr("src.core.events.database._async_session_factory", factory)
    return factory


async def test_collect_returns_none_before_any_org(session_factory):
    assert await checkin.collect() is None


async def test_collect_reports_version_mode_domain_and_totals(
    session_factory, monkeypatch, org, other_org, admin_user
):
    _self_hosted(monkeypatch, mode="oss")
    monkeypatch.setattr("src.core.version.get_learnhouse_version", lambda: "9.9.9")
    monkeypatch.delenv("LEARNHOUSE_HLS_ENABLED", raising=False)

    fields = await checkin.collect()

    assert fields["id"] == checkin.instance_id("org_test")
    assert (fields["v"], fields["m"], fields["d"], fields["t"]) == ("9.9.9", "oss", "learn.example.com", "single")
    # Fixtures create two orgs and one admin who signed up just now and never logged in.
    assert (fields["o"], fields["u"], fields["au"], fields["nu"]) == (2, 1, 0, 1)
    assert all(fields[k] == 0 for k in ("c", "cp", "a", "e", "e30", "ec", "cert"))
    assert fields["age"] == 0
    assert fields["db"].startswith("sqlite")
    assert fields["rt"] in ("k8s", "docker", "bare")
    assert fields["cpu"] >= 1 and fields["arch"]
    assert fields["f"] == "mcp" or fields["f"] == ""
    assert "aip" not in fields


def _install(tmp_path, report=None):
    """A small API folder and the web app's report next to it."""
    api = tmp_path / "api"
    for name in ("app.py", "config/config.py", "src/a.py", "src/tests/test_a.py"):
        (api / name).parent.mkdir(parents=True, exist_ok=True)
        (api / name).write_bytes(b"x = 1\n")
    web = tmp_path / "attribution.json"
    if report is not None:
        web.write_text(report)
    return api, web


def test_code_state_tells_an_edited_install_apart(tmp_path):
    api, web = _install(tmp_path, '{"changed": 0, "source": "0123abcd"}')
    shipped = checkin._code_state(api, web)
    assert shipped["mod"] == 0
    assert re.fullmatch(r"[0-9a-f]{8}-0123abcd", shipped["fp"])

    # Tests and line endings are not an edit; any source file is.
    (api / "src/tests/test_a.py").write_text("x = 2\n")
    (api / "src/a.py").write_bytes(b"x = 1\r\n")
    assert checkin._code_state(api, web) == shipped
    (api / "src/a.py").write_text("x = 2\n")
    assert checkin._code_state(api, web)["fp"] != shipped["fp"]

    web.write_text('{"changed": 2, "source": "ffffffff"}')
    changed = checkin._code_state(api, web)
    assert changed["mod"] == 2 and changed["fp"].endswith("-ffffffff")


@pytest.mark.parametrize("report", [None, "not json", "[]", '{"source": "0123abcd"}', '{"changed": "x", "source": "1"}'])
def test_code_state_without_a_usable_web_report(tmp_path, report):
    state = checkin._code_state(*_install(tmp_path, report))
    assert "mod" not in state and re.fullmatch(r"[0-9a-f]{8}-", state["fp"])


def test_code_state_drops_a_bad_checksum_and_an_unreadable_api(tmp_path):
    _, web = _install(tmp_path, '{"changed": 1, "source": "<script>"}')
    assert checkin._code_state(tmp_path / "missing", web) == {"mod": 1}


async def test_collect_reports_the_code_state(session_factory, monkeypatch, org):
    _self_hosted(monkeypatch, mode="oss")
    monkeypatch.setattr(checkin, "_code_state", lambda: {"mod": 1, "fp": "0123abcd-ffffffff"})
    fields = await checkin.collect()
    assert (fields["mod"], fields["fp"]) == (1, "0123abcd-ffffffff")


async def test_collect_names_the_ai_provider_when_ai_is_on(session_factory, monkeypatch, org):
    _self_hosted(monkeypatch, everything=True)
    fields = await checkin.collect()
    assert "ai" in fields["f"].split(",") and fields["aip"] == "openai"
    assert fields["t"] == "multi"


async def test_collect_reports_usage_content_and_server_fields(
    session_factory, monkeypatch, org, admin_user, activity
):
    _self_hosted(monkeypatch, mode="oss")
    fields = await checkin.collect()

    # One course with one chapter and one dynamic page, all created just now.
    assert (fields["c"], fields["cp"], fields["c30"], fields["ch"]) == (1, 1, 1, 1)
    assert (fields["a"], fields["a30"]) == (1, 1)
    assert fields["at"] == "dynamic:1"
    # Nobody has an activity day, verified email or MFA yet.
    assert all(fields[k] == 0 for k in ("dau", "wau", "mau", "ver", "mfa"))
    assert fields["sm"] == "unknown:1"
    # Totals for features the install has not used are still sent as zero.
    for key in ("path", "com", "pod", "ug", "lp", "cd", "tok", "wh", "bot", "mcp", "ai30"):
        assert fields[key] == 0, key
    # The fixture admin role belongs to the org, so it counts as a custom role.
    assert fields["role"] == 1
    # SQLite has no database size; the field is left out rather than faked.
    assert "dbsz" not in fields
    assert fields["mem"] >= 0 and fields["up"] >= 0
    assert fields["py"].count(".") == 1 and fields["os"]


async def test_collect_drops_empty_groups(session_factory, monkeypatch, org):
    _self_hosted(monkeypatch)
    fields = await checkin.collect()
    assert "at" not in fields and "cl" not in fields


async def test_count_returns_none_when_the_database_cannot_answer(db):
    from sqlalchemy import text

    assert await checkin._count(db, text("SELECT COUNT(*) FROM no_such_table")) is None
    assert await checkin._count(db, text("SELECT 3")) == 3


async def test_count_builds_lazily_and_survives_a_missing_model(db):
    from sqlalchemy import text

    assert await checkin._count(db, lambda: text("SELECT 4")) == 4
    assert await checkin._count(db, lambda: checkin._model("src.db.no_such_module", "X")) is None


async def test_groups_merge_clean_keys_and_cap_the_list(db):
    from sqlalchemy import text

    rows = (
        "SELECT 'TYPE_VIDEO' AS k, 3 AS n UNION ALL SELECT 'video', 2"
        " UNION ALL SELECT NULL, 1 UNION ALL SELECT 'Bad Key!', 4 UNION ALL SELECT 'zero', 0"
    )
    assert await checkin._groups(db, text(rows)) == "video:5,other:4,unknown:1"
    assert await checkin._groups(db, lambda: text(rows), limit=1) == "video:5"
    assert await checkin._groups(db, text("SELECT 'a', 1 WHERE 1 = 0")) == ""
    assert await checkin._groups(db, text("SELECT k, n FROM no_such_table")) is None


def test_group_key():
    from src.db.courses.activities import ActivityTypeEnum

    assert checkin._group_key(ActivityTypeEnum.TYPE_SCORM) == "scorm"
    assert checkin._group_key(None) == "unknown"
    assert checkin._group_key(" Email ") == "email"
    assert checkin._group_key("x" * 30) == "other"


def test_memory_gb(monkeypatch):
    assert checkin._memory_gb() >= 0

    def broken(_name):
        raise ValueError("unsupported")

    monkeypatch.setattr(checkin.os, "sysconf", broken, raising=False)
    assert checkin._memory_gb() == 0


def test_features_all_off_and_all_on(monkeypatch):
    monkeypatch.delenv("LEARNHOUSE_HLS_ENABLED", raising=False)
    assert checkin._features(_config()) == []
    monkeypatch.setenv("LEARNHOUSE_HLS_ENABLED", "true")
    assert checkin._features(_config(everything=True)) == [
        "ai", "s3", "email-smtp", "redis", "stripe", "mcp", "code", "sentry", "hls",
    ]


def test_features_resend_and_missing_optional_sections(monkeypatch):
    monkeypatch.delenv("LEARNHOUSE_HLS_ENABLED", raising=False)
    cfg = _config()
    cfg.mailing_config.resend_api_key = "re_x"
    del cfg.ai_config
    del cfg.mcp_config
    assert checkin._features(cfg) == ["email-resend"]


def test_ai_provider_is_a_short_slug_or_nothing():
    assert checkin._ai_provider(_config(everything=True)) == "openai"
    cfg = _config(everything=True)
    cfg.ai_config.provider = "Not a slug!"
    assert checkin._ai_provider(cfg) == ""
    assert checkin._ai_provider(SimpleNamespace()) == ""


def test_runtime(monkeypatch):
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    assert checkin._runtime() == "k8s"
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST")
    monkeypatch.setattr(checkin.os.path, "exists", lambda path: path == "/.dockerenv")
    assert checkin._runtime() == "docker"
    monkeypatch.setattr(checkin.os.path, "exists", lambda path: False)
    assert checkin._runtime() == "bare"


def test_age_days():
    from datetime import date

    today = date(2026, 12, 9)
    assert checkin._age_days("2026-12-01 10:00:00.123", today) == 8
    assert checkin._age_days("2026-12-01T10:00:00", today) == 8
    assert checkin._age_days("2027-01-01", today) == 0
    assert checkin._age_days(None, today) == 0
    assert checkin._age_days("garbage", today) == 0


def test_db_label():
    assert checkin._db_label(SimpleNamespace(name="postgresql", server_version_info=(16, 4))) == "postgresql-16"
    assert checkin._db_label(SimpleNamespace(name="sqlite", server_version_info=None)) == "sqlite"
    assert checkin._db_label(SimpleNamespace(name="other")) == "other"


class _Recorder:
    """Stands in for httpx.AsyncClient and answers with ``status``."""

    def __init__(self, status=200):
        self.status = status
        self.requests = []

    def __call__(self, **kwargs):
        def handler(request):
            self.requests.append(request)
            return httpx.Response(self.status)

        return _RealAsyncClient(transport=httpx.MockTransport(handler), **kwargs)


_RealAsyncClient = httpx.AsyncClient

FIELDS = {"id": "abc", "v": "1.4.5", "m": "oss", "d": "learn.example.com", "o": 1, "u": 3}


async def _fields():
    return dict(FIELDS)


async def test_send_once_sends_the_fields(monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(checkin, "collect", _fields)
    monkeypatch.setattr(httpx, "AsyncClient", recorder)

    assert await checkin.send_once() is True

    (request,) = recorder.requests
    url = urlsplit(str(request.url))
    assert f"{url.scheme}://{url.netloc}{url.path}" == checkin.DEFAULT_URL
    assert {k: v[0] for k, v in parse_qs(url.query).items()} == {k: str(v) for k, v in FIELDS.items()}
    assert request.headers["User-Agent"] == "LearnHouse/1.4.5"


async def test_send_once_honours_the_url_override(monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(checkin, "collect", _fields)
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    monkeypatch.setenv("LEARNHOUSE_TELEMETRY_URL", "http://localhost:8787/p.gif")

    assert await checkin.send_once() is True
    assert str(recorder.requests[0].url).startswith("http://localhost:8787/p.gif?")


async def test_send_once_reports_a_rejected_check_in(monkeypatch):
    monkeypatch.setattr(checkin, "collect", _fields)
    monkeypatch.setattr(httpx, "AsyncClient", _Recorder(status=400))
    assert await checkin.send_once() is False


async def test_send_once_skips_without_an_org(monkeypatch):
    recorder = _Recorder()

    async def nothing():
        return None

    monkeypatch.setattr(checkin, "collect", nothing)
    monkeypatch.setattr(httpx, "AsyncClient", recorder)
    assert await checkin.send_once() is False
    assert recorder.requests == []


async def test_send_once_never_raises(monkeypatch):
    async def boom():
        raise RuntimeError("database down")

    monkeypatch.setattr(checkin, "collect", boom)
    assert await checkin.send_once() is False


async def test_send_once_lets_cancellation_through(monkeypatch):
    async def cancelled():
        raise asyncio.CancelledError

    monkeypatch.setattr(checkin, "collect", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await checkin.send_once()


async def test_loop_waits_then_checks_in_daily(monkeypatch):
    sleeps, sends = [], []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 3:
            raise asyncio.CancelledError

    async def fake_send():
        sends.append(1)
        return True

    monkeypatch.setattr(checkin.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(checkin, "send_once", fake_send)

    with pytest.raises(asyncio.CancelledError):
        await checkin._loop()

    assert sleeps == [checkin.STARTUP_DELAY_SECONDS, checkin.INTERVAL_SECONDS, checkin.INTERVAL_SECONDS]
    assert len(sends) == 2


async def test_start_scheduler_stays_off_under_tests():
    checkin.start_scheduler()
    assert checkin._task is None


async def test_start_and_stop_scheduler(monkeypatch, caplog):
    _self_hosted(monkeypatch)

    async def forever():
        await asyncio.Event().wait()

    monkeypatch.setattr(checkin, "_loop", forever)
    with caplog.at_level("INFO", logger=checkin.__name__):
        checkin.start_scheduler()
    assert checkin._task is not None
    assert "LEARNHOUSE_TELEMETRY_DISABLED" in caplog.text

    await checkin.stop_scheduler()
    assert checkin._task is None
    # Stopping twice is fine.
    await checkin.stop_scheduler()


async def test_start_scheduler_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("config unreadable")

    monkeypatch.setattr(checkin, "_skip_reason", boom)
    checkin.start_scheduler()
    assert checkin._task is None
