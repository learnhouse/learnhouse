"""The shared Redis client and detached tasks behind the event streams."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.services.utils import redis_stream


def test_one_client_is_shared_and_none_without_redis(monkeypatch):
    def config(url):
        return SimpleNamespace(redis_config=SimpleNamespace(redis_connection_string=url))

    monkeypatch.setattr(redis_stream, "_async_client", None)
    with patch.object(redis_stream, "get_learnhouse_config", return_value=config("")):
        assert redis_stream.get_async_redis() is None
    with patch.object(redis_stream, "get_learnhouse_config", return_value=config("redis://localhost:1/0")):
        client = redis_stream.get_async_redis()
        assert client is not None and redis_stream.get_async_redis() is client


async def test_a_cancelled_wait_leaves_the_work_running():
    done = asyncio.Event()

    async def work():
        await asyncio.sleep(0.02)
        done.set()

    waiting = asyncio.create_task(redis_stream._await_detached(redis_stream._spawn(work())))
    await asyncio.sleep(0)
    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    await asyncio.wait_for(done.wait(), 1)
    with pytest.raises(RuntimeError):
        await redis_stream._spawn(_fails())


async def _fails():
    raise RuntimeError("seen by who awaits it")
