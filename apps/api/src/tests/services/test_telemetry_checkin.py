"""The anonymous instance check-in: what it sends, when it stays off, and that it never raises."""

import asyncio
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


def _config(development_mode=False, frontend_domain="learn.example.com"):
    return SimpleNamespace(
        general_config=SimpleNamespace(development_mode=development_mode),
        hosting_config=SimpleNamespace(frontend_domain=frontend_domain),
    )


def _self_hosted(monkeypatch, mode="oss", development_mode=False):
    """Pretend this is a real self-hosted install, not the test run."""
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setattr("config.config.get_learnhouse_config", lambda: _config(development_mode))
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


async def test_collect_reports_version_mode_domain_and_counts(
    session_factory, monkeypatch, org, other_org, admin_user
):
    _self_hosted(monkeypatch, mode="oss")
    monkeypatch.setattr("src.core.version.get_learnhouse_version", lambda: "9.9.9")

    fields = await checkin.collect()

    assert fields == {
        "id": checkin.instance_id("org_test"),
        "v": "9.9.9",
        "m": "oss",
        "d": "learn.example.com",
        "o": 2,
        "u": 1,
    }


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
