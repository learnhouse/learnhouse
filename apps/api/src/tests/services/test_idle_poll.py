"""Idle back-off of the in-app Redis queue consumers (src/services/utils/idle_poll.py)
and how the HLS, captions and content indexing consumers use it."""

import asyncio
import threading
from unittest.mock import MagicMock

import pytest

from src.services.utils import hls_jobs, idle_poll
from src.services.utils.idle_poll import MAX_IDLE_SECONDS, IdleBackoff


async def _fast_waits(monkeypatch):
    """Record each idle wait instead of sleeping."""
    waits: list[float] = []

    async def wait(event, timeout):
        waits.append(timeout)

    monkeypatch.setattr(idle_poll, "_wait", wait)
    return waits


# ─── the helper ───────────────────────────────────────────────────────────────


async def test_waits_double_up_to_the_cap_and_reset_on_work(monkeypatch):
    waits = await _fast_waits(monkeypatch)
    b = IdleBackoff(2, maximum=10)
    for _ in range(5):
        await b.idle()
    assert waits == [2, 4, 8, 10, 10]
    b.found()
    await b.idle()
    assert waits[-1] == 2


def test_bounds():
    assert IdleBackoff(-1).base == 0 and IdleBackoff(-1).maximum == MAX_IDLE_SECONDS
    assert IdleBackoff(40).maximum == 40  # the cap never undercuts the normal pace


async def test_a_zero_pace_stays_zero():
    b = IdleBackoff(0)
    await b.idle()
    await b.idle()
    assert b.delay == 0


async def test_wake_cuts_the_wait_short_and_resets_the_pace():
    b = IdleBackoff(0.01, maximum=60)
    b.wake()  # nothing waiting yet: a no-op
    await b.idle()
    b.delay = 60
    waiter = asyncio.create_task(b.idle())
    await asyncio.sleep(0)
    threading.Thread(target=b.wake).start()  # from another thread
    await asyncio.wait_for(waiter, 2)
    assert b.delay == 0.01


async def test_wake_after_the_loop_closed_is_ignored():
    b = IdleBackoff(0)
    await b.idle()
    b._loop = MagicMock(call_soon_threadsafe=MagicMock(side_effect=RuntimeError("Event loop is closed")))
    b.wake()


async def test_a_new_event_loop_gets_a_new_event():
    b = IdleBackoff(0)
    await b.idle()
    b._loop = object()  # as if the last wait ran on another loop
    first = b._event
    await b.idle()
    assert b._event is not first


# ─── the consumers ────────────────────────────────────────────────────────────


class _Queue:
    """lpop returns the given items, then stops the consumer loop."""

    def __init__(self, items):
        self.items = list(items)
        self.pushed: list[str] = []

    def lpop(self, key):
        if not self.items:
            raise asyncio.CancelledError()
        return self.items.pop(0)

    def rpush(self, key, value):
        self.pushed.append(value)

    def set(self, *a, **k):
        return True


async def test_hls_consumer_resets_after_work(monkeypatch):
    waits = await _fast_waits(monkeypatch)
    ran = []

    async def transcode(uuid):
        ran.append(uuid)

    monkeypatch.setattr(hls_jobs, "transcode_activity", transcode)
    monkeypatch.setattr(hls_jobs, "get_redis_client", lambda: _Queue([None, None, b"act_1", None]))
    with pytest.raises(asyncio.CancelledError):
        await hls_jobs._consumer_loop(poll_seconds=2)
    await asyncio.sleep(0)
    assert waits[:2] == [2, 4] and waits[-1] == 2 and ran == ["act_1"]


