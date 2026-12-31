"""More tests for src/services/messaging/realtime.py: the async client,
error branches, and the SSE loop's heartbeat, parse fallback and teardown."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from redis.exceptions import TimeoutError as RedisTimeout

from src.services.messaging import realtime
from src.tests.services.test_messaging_realtime import FakeAsyncRedis, FakeSyncRedis


def _config(url):
    return SimpleNamespace(redis_config=SimpleNamespace(redis_connection_string=url))


def test_get_async_redis_builds_client_once(monkeypatch):
    monkeypatch.setattr(realtime, "_async_client", None)
    client = MagicMock()
    with patch.object(realtime, "get_learnhouse_config", return_value=_config("redis://x:1/0")), \
         patch.object(realtime.aioredis, "from_url", return_value=client) as from_url:
        assert realtime.get_async_redis() is client
        assert realtime.get_async_redis() is client
    from_url.assert_called_once_with("redis://x:1/0", decode_responses=True)


def test_get_async_redis_without_url(monkeypatch):
    monkeypatch.setattr(realtime, "_async_client", None)
    with patch.object(realtime, "get_learnhouse_config", return_value=_config("")):
        assert realtime.get_async_redis() is None


def test_online_user_ids_empty_set():
    r = FakeSyncRedis()
    with patch("src.services.messaging.realtime.get_redis_client", return_value=r):
        assert realtime.online_user_ids(4) == set()


def test_redis_errors_are_swallowed():
    r = MagicMock()
    r.pipeline.side_effect = RuntimeError("down")
    r.publish.side_effect = RuntimeError("down")
    r.smembers.side_effect = RuntimeError("down")
    r.exists.side_effect = RuntimeError("down")
    with patch("src.services.messaging.realtime.get_redis_client", return_value=r):
        realtime.publish_to_users(1, [1], {"type": "x"})
        realtime.publish_to_org(1, {"type": "x"})
        assert realtime.online_user_ids(1) == set()
        assert realtime.is_online(1, 1) is False


async def _collect(gen):
    return [chunk async for chunk in gen]


def _disconnect_after(n):
    calls = {"n": 0}

    async def is_disconnected():
        calls["n"] += 1
        return calls["n"] > n

    return is_disconnected


async def _no_presence(online):
    return None


async def _noop():
    pass


async def test_event_stream_heartbeat_and_raw_data():
    fake = FakeAsyncRedis([{"type": "message", "data": "not json"}])
    with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
         patch("src.services.messaging.realtime.online_user_ids", return_value=set()), \
         patch.object(realtime, "HEARTBEAT_SECONDS", 0):
        chunks = await _collect(realtime.event_stream(
            2, 5, {"type": "hello"}, _no_presence, _noop, _disconnect_after(1)
        ))
    assert chunks[1:] == ["data: not json\n\n", ": ping\n\n"]
    assert "msg:presence:2:5" not in fake.keys  # removed on disconnect
    assert fake.published == []


async def test_event_stream_cancelled_still_cleans_up():
    fake = FakeAsyncRedis([])

    async def cancelled(**kwargs):
        raise asyncio.CancelledError

    fake._pubsub.get_message = cancelled
    offline = MagicMock()

    async def on_offline():
        offline()

    with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
         patch("src.services.messaging.realtime.online_user_ids", return_value=set()):
        chunks = await _collect(realtime.event_stream(
            2, 5, {"type": "hello"}, _no_presence, on_offline, _disconnect_after(5)
        ))
    assert len(chunks) == 1
    offline.assert_called_once()
    assert fake.counters == {}


async def test_event_stream_teardown_errors_are_swallowed():
    fake = FakeAsyncRedis([])

    async def boom(*args, **kwargs):
        raise RuntimeError("down")

    fake._pubsub.unsubscribe = boom
    fake.decr = boom
    with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
         patch("src.services.messaging.realtime.online_user_ids", return_value=set()):
        chunks = await _collect(realtime.event_stream(
            2, 5, {"type": "hello"}, _no_presence, _noop, _disconnect_after(0)
        ))
    assert json.loads(chunks[0][6:])["type"] == "hello"


async def test_offline_write_survives_a_cancelled_teardown():
    """A closed tab cancels the stream while it is marking the user offline.
    The DB write used to be interrupted mid-query (Sentry: the pool logged
    "Exception terminating connection"); it now finishes in its own task."""
    fake = FakeAsyncRedis([])
    started, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def on_offline():
        started.set()
        await release.wait()
        finished.set()

    async def consume():
        with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
             patch("src.services.messaging.realtime.online_user_ids", return_value=set()):
            await _collect(realtime.event_stream(
                2, 5, {"type": "hello"}, _no_presence, on_offline, _disconnect_after(0)
            ))

    consumer = asyncio.create_task(consume())
    await asyncio.wait_for(started.wait(), 2)
    consumer.cancel()
    await asyncio.gather(consumer, return_exceptions=True)
    assert not finished.is_set()
    release.set()
    await asyncio.wait_for(finished.wait(), 2)


async def test_offline_runs_even_when_unsubscribe_is_re_cancelled():
    """On disconnect the request's cancel scope re-cancels every await in the
    teardown. A cancelled unsubscribe used to escape the finally block before
    ``_go_offline`` was scheduled, so the presence counter drifted."""
    fake = FakeAsyncRedis([])
    block = asyncio.Event()

    async def cancelled(**kwargs):
        raise asyncio.CancelledError

    async def stuck_unsubscribe(*args, **kwargs):
        await block.wait()

    fake._pubsub.get_message = cancelled
    fake._pubsub.unsubscribe = stuck_unsubscribe
    offline = asyncio.Event()

    async def on_offline():
        offline.set()

    async def consume():
        with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
             patch("src.services.messaging.realtime.online_user_ids", return_value=set()):
            await _collect(realtime.event_stream(
                2, 5, {"type": "hello"}, _no_presence, on_offline, _disconnect_after(5)
            ))

    consumer = asyncio.create_task(consume())
    await asyncio.wait_for(offline.wait(), 2)
    # Cancelled again while the unsubscribe is still pending: the generator
    # ends, the teardown task keeps going on its own.
    consumer.cancel()
    await asyncio.gather(consumer, return_exceptions=True)
    assert fake.counters == {}
    block.set()
    await asyncio.sleep(0)
    for _ in range(10):
        if not realtime._offline_tasks:
            break
        await asyncio.sleep(0.01)
    assert not realtime._offline_tasks


async def test_teardown_survives_a_cancelled_unsubscribe():
    fake = FakeAsyncRedis([])

    async def cancelled_unsubscribe(*args, **kwargs):
        raise asyncio.CancelledError

    fake._pubsub.unsubscribe = cancelled_unsubscribe
    offline = MagicMock()

    async def on_offline():
        offline()

    with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
         patch("src.services.messaging.realtime.online_user_ids", return_value=set()):
        chunks = await _collect(realtime.event_stream(
            2, 5, {"type": "hello"}, _no_presence, on_offline, _disconnect_after(0)
        ))
    assert len(chunks) == 1
    offline.assert_called_once()
    assert fake.counters == {}


def _timing_out(times=None):
    """Fails like a Redis that does not answer, always or the first ``times``."""
    left = {"n": times}

    async def call(*args, **kwargs):
        if left["n"] is None or left["n"] > 0:
            left["n"] = None if left["n"] is None else left["n"] - 1
            raise RedisTimeout("Timeout reading from redis")

    return call


async def test_a_missed_heartbeat_keeps_the_stream_open():
    fake = FakeAsyncRedis([])
    with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
         patch("src.services.messaging.realtime.online_user_ids", return_value=set()), \
         patch.object(realtime, "_heartbeat", _timing_out(times=1)), \
         patch.object(realtime, "HEARTBEAT_SECONDS", 0):
        chunks = await _collect(realtime.event_stream(
            2, 5, {"type": "hello"}, _no_presence, _noop, _disconnect_after(2)
        ))
    assert chunks[1:] == [": ping\n\n", ": ping\n\n"]


@pytest.mark.parametrize("broken", ["subscribe", "connect", "read"])
async def test_losing_redis_ends_the_stream_quietly(broken):
    """An error here reaches nobody: the response has started. The browser
    opens a new stream when this one ends."""
    fake = FakeAsyncRedis([])
    closed = MagicMock()

    async def aclose():
        closed()

    fake._pubsub.aclose = aclose
    if broken == "subscribe":
        fake._pubsub.subscribe = _timing_out()
    elif broken == "connect":
        fake.incr = _timing_out()
    else:
        fake._pubsub.get_message = _timing_out()
    with patch("src.services.messaging.realtime.get_async_redis", return_value=fake), \
         patch("src.services.messaging.realtime.online_user_ids", return_value=set()):
        chunks = await _collect(realtime.event_stream(
            2, 5, {"type": "hello"}, _no_presence, _noop, _disconnect_after(5)
        ))
    assert len(chunks) == (1 if broken == "read" else 0)
    closed.assert_called_once()
