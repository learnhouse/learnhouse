"""Idle back-off of the in-app Redis queue consumers (src/services/utils/idle_poll.py)
and how the HLS, captions and content indexing consumers use it."""

import asyncio
import threading
from unittest.mock import MagicMock, patch

import pytest

from src.services.ai.rag import queue as rag_queue
from src.services.utils import caption_jobs, hls_jobs, idle_poll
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


@pytest.mark.parametrize("module", [hls_jobs, caption_jobs])
async def test_consumers_back_off_while_the_queue_is_empty(module, monkeypatch):
    waits = await _fast_waits(monkeypatch)
    monkeypatch.setattr(module, "get_redis_client", lambda: _Queue([None, None, None]))
    with pytest.raises(asyncio.CancelledError):
        await module._consumer_loop(poll_seconds=2)
    assert waits == [2, 4, 8]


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


async def test_captions_consumer_resets_after_work(monkeypatch):
    waits = await _fast_waits(monkeypatch)

    async def generate(uuid):
        return True

    monkeypatch.setattr(caption_jobs, "generate_activity_captions", generate)
    monkeypatch.setattr(caption_jobs, "get_redis_client", lambda: _Queue([None, None, b"act_1", None]))
    with pytest.raises(asyncio.CancelledError):
        await caption_jobs._consumer_loop(poll_seconds=2)
    assert waits[:2] == [2, 4] and waits[-1] == 2


async def test_enqueue_wakes_this_process_consumer(monkeypatch):
    q = _Queue([])
    monkeypatch.setattr(hls_jobs, "get_redis_client", lambda: q)
    monkeypatch.setattr(hls_jobs, "hls_enabled", lambda: True)
    monkeypatch.setattr(caption_jobs, "get_redis_client", lambda: q)
    for module in (hls_jobs, caption_jobs):
        monkeypatch.setattr(module, "_backoff", MagicMock())
    hls_jobs.enqueue("act_1")
    hls_jobs.enqueue_block("act_1", "block_1")
    caption_jobs.enqueue("act_2")
    assert hls_jobs._backoff.wake.call_count == 2
    assert caption_jobs._backoff.wake.call_count == 1
    assert len(q.pushed) == 3


async def test_a_failed_enqueue_does_not_wake(monkeypatch):
    broken = MagicMock(rpush=MagicMock(side_effect=RuntimeError("down")), set=MagicMock(return_value=True))
    monkeypatch.setattr(hls_jobs, "get_redis_client", lambda: broken)
    monkeypatch.setattr(hls_jobs, "hls_enabled", lambda: True)
    monkeypatch.setattr(caption_jobs, "get_redis_client", lambda: broken)
    for module in (hls_jobs, caption_jobs):
        monkeypatch.setattr(module, "_backoff", MagicMock())
    hls_jobs.enqueue("act_1")
    caption_jobs.enqueue("act_2")
    hls_jobs._backoff.wake.assert_not_called()
    caption_jobs._backoff.wake.assert_not_called()


async def test_enqueue_without_a_consumer_is_fine(monkeypatch):
    q = _Queue([])
    monkeypatch.setattr(hls_jobs, "get_redis_client", lambda: q)
    monkeypatch.setattr(hls_jobs, "hls_enabled", lambda: True)
    monkeypatch.setattr(hls_jobs, "_backoff", None)
    monkeypatch.setattr(caption_jobs, "get_redis_client", lambda: q)
    monkeypatch.setattr(caption_jobs, "_backoff", None)
    hls_jobs.enqueue("act_1")
    caption_jobs.enqueue("act_2")
    assert q.pushed == ["act_1", "act_2"]


async def test_rag_consumer_backs_off_and_resets(monkeypatch):
    waits = await _fast_waits(monkeypatch)
    claims = iter([None, None, ("bogus", False), None])

    def claim(client):
        try:
            return next(claims)
        except StopIteration:
            raise asyncio.CancelledError()

    monkeypatch.setattr(rag_queue, "POLL_SECONDS", 2.0)
    monkeypatch.setattr(rag_queue, "_claim_due", claim)
    with patch.object(rag_queue, "get_redis_client", return_value=MagicMock()):
        with pytest.raises(asyncio.CancelledError):
            await rag_queue._consumer_loop()
    # Two empty polls, then a claim (even an unreadable one) resets the pace.
    assert waits == [2.0, 4.0, 2.0, 4.0]
