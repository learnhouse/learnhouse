"""Redis pub/sub plumbing for server-sent event streams."""

from __future__ import annotations

import asyncio
from typing import Optional

import redis.asyncio as aioredis

from config.config import get_learnhouse_config

_async_client: Optional[aioredis.Redis] = None
# Strong references to in-flight offline tasks so they aren't garbage
# collected before they finish.
_offline_tasks: set[asyncio.Task] = set()


def get_async_redis() -> Optional[aioredis.Redis]:
    global _async_client
    if _async_client is None:
        url = get_learnhouse_config().redis_config.redis_connection_string
        if not url:
            return None
        _async_client = aioredis.from_url(url, decode_responses=True)
    return _async_client


async def _close_pubsub(pubsub) -> None:
    try:
        await pubsub.unsubscribe()
        await pubsub.aclose()
    except Exception:
        pass


def _spawn(coro) -> asyncio.Task:
    """Run ``coro`` as its own task, held by a strong reference until done."""
    task = asyncio.create_task(coro)
    _offline_tasks.add(task)
    task.add_done_callback(_offline_tasks.discard)
    return task


async def _await_detached(*tasks: asyncio.Task) -> None:
    """Wait for ``tasks`` when we can; if we are cancelled (again), they carry
    on by themselves."""
    try:
        await asyncio.shield(asyncio.gather(*tasks, return_exceptions=True))
    except asyncio.CancelledError:
        pass
