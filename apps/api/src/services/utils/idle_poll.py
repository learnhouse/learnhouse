"""Idle back-off for the in-app Redis queue consumers.

Every API process polls its queues (HLS, captions, content indexing). Polling
every couple of seconds while the queues are empty is most of the Redis traffic
on a quiet day, and hosted Redis bills per command. After each empty poll a
consumer waits twice as long, up to ``MAX_IDLE_SECONDS``; it goes back to its
normal pace as soon as it finds work, and an enqueue from the same process
wakes it straight away.
"""

from __future__ import annotations

import asyncio
from typing import Optional

MAX_IDLE_SECONDS = 30.0


async def _wait(event: asyncio.Event, timeout: float) -> None:
    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        pass


class IdleBackoff:
    def __init__(self, base: float, maximum: float = MAX_IDLE_SECONDS) -> None:
        self.base = max(0.0, float(base))
        self.maximum = max(self.base, float(maximum))
        self.delay = self.base
        self._event: Optional[asyncio.Event] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def found(self) -> None:
        """A poll returned work: poll at the normal pace again."""
        self.delay = self.base

    async def idle(self) -> None:
        """Wait after an empty poll (or until woken), then lengthen the next wait."""
        loop = asyncio.get_running_loop()
        if self._event is None or self._loop is not loop:
            self._loop, self._event = loop, asyncio.Event()
        await _wait(self._event, self.delay)
        woken = self._event.is_set()
        self._event.clear()
        self.delay = self.base if woken else min(max(self.delay * 2, self.base), self.maximum)

    def wake(self) -> None:
        """Cut the current wait short. Safe from any thread; a no-op before the
        consumer first waits or after its loop has closed."""
        loop, event = self._loop, self._event
        if loop is None or event is None:
            return
        try:
            loop.call_soon_threadsafe(event.set)
        except RuntimeError:  # the loop is closed
            pass
