"""Per-call overhead of the shared LLM layer (src/services/ai/llm).

Providers are shared per event loop, so model and embedding calls reuse warm
HTTP connections instead of opening a new TCP + TLS connection each time, and
streamed text sends its first delta without waiting for a batching window.
No network calls: an in-process HTTP server counts the connections it accepts.
"""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from pydantic_ai.models.function import FunctionModel

from src.services.ai import metering
from src.services.ai.llm import client as client_mod
from src.services.ai.llm import embeddings as embeddings_mod
from src.services.ai.llm import provider as provider_mod
from src.services.ai.llm.routing import set_model_builder


def _patch_ai_config(monkeypatch, **overrides):
    fields = {"provider": None, "api_key": None, "base_url": None, "gemini_api_key": None,
              "embedding_provider": None, "embedding_model": None, "embedding_dimensions": None}
    fields.update(overrides)
    cfg = SimpleNamespace(**fields)
    fake = lambda: SimpleNamespace(ai_config=cfg, site_name="LearnHouse")  # noqa: E731
    monkeypatch.setattr(provider_mod, "get_learnhouse_config", fake)
    monkeypatch.setattr(embeddings_mod, "get_learnhouse_config", fake)


# ── shared_provider ─────────────────────────────────────────────────────────


class _Thing:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


async def test_shared_provider_is_reused_per_loop_and_arguments():
    a = provider_mod.shared_provider(_Thing, api_key="k1", base_url=None)
    assert provider_mod.shared_provider(_Thing, base_url=None, api_key="k1") is a
    assert provider_mod.shared_provider(_Thing, api_key="k2", base_url=None) is not a


def test_shared_provider_outside_a_loop_builds_a_new_one():
    assert provider_mod.shared_provider(_Thing, api_key="k") is not provider_mod.shared_provider(_Thing, api_key="k")


async def test_shared_provider_is_bounded_per_loop(monkeypatch):
    monkeypatch.setattr(provider_mod, "_SHARED_PER_LOOP", 2)
    first = provider_mod.shared_provider(_Thing, api_key="a")
    provider_mod.shared_provider(_Thing, api_key="b")
    provider_mod.shared_provider(_Thing, api_key="c")  # over the cap: the loop's cache starts over
    per_loop = provider_mod._shared[asyncio.get_running_loop()]
    assert len(per_loop) == 1
    assert provider_mod.shared_provider(_Thing, api_key="a") is not first


async def test_shared_provider_is_separate_per_event_loop():
    here = provider_mod.shared_provider(_Thing, api_key="k")

    async def build():
        return provider_mod.shared_provider(_Thing, api_key="k")

    other = await asyncio.to_thread(asyncio.run, build())
    assert other is not here


# ── models and embeddings share their provider ──────────────────────────────


@pytest.mark.parametrize(
    "provider,model_name,extra",
    [
        ("google", "gemini-2.5-flash", {}),
        ("openai", "gpt-4o", {}),
        ("openrouter", "openai/gpt-4o-mini", {}),
        ("anthropic", "claude-sonnet-4-5", {}),
        ("deepseek", "deepseek-chat", {}),
        ("moonshot", "kimi-k2", {}),
        ("mistral", "mistral-large", {}),
        ("ollama", "llama3.2", {"api_key": None}),
    ],
)
async def test_models_share_their_provider_on_a_loop(monkeypatch, provider, model_name, extra):
    set_model_builder(None)
    _patch_ai_config(monkeypatch, **{"provider": provider, "api_key": "test-key", **extra})
    first = provider_mod.build_model(model_name).wrapped
    second = provider_mod.build_model(model_name).wrapped
    assert first is not second  # models stay per call (settings, profile)
    assert first.provider is second.provider


async def test_bedrock_models_share_their_provider(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    _patch_ai_config(monkeypatch, provider="bedrock", api_key=None)
    name = "anthropic.claude-sonnet-4-5-20250929-v1:0"
    assert provider_mod.build_model(name).wrapped.provider is provider_mod.build_model(name).wrapped.provider


@pytest.mark.parametrize(
    "config",
    [
        {"provider": "google", "api_key": "g-key"},
        {"provider": "openai", "api_key": "o-key"},
        {"provider": "ollama"},
        {"provider": "anthropic", "api_key": "a-key", "gemini_api_key": "g-key"},
    ],
)
async def test_embedding_models_share_their_provider(monkeypatch, config):
    _patch_ai_config(monkeypatch, **config)
    first = embeddings_mod.build_embedding_model()
    assert embeddings_mod.build_embedding_model()._provider is first._provider


async def test_generate_reuses_one_connection(monkeypatch):
    """Twenty calls through an OpenAI-compatible provider open one TCP
    connection, not twenty."""
    accepted = 0
    body = json.dumps({
        "id": "x", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
    }).encode()

    async def handle(reader, writer):
        nonlocal accepted
        accepted += 1
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                length = next(
                    (int(line.split(b":")[1]) for line in head.split(b"\r\n") if line.lower().startswith(b"content-length:")),
                    0,
                )
                await reader.readexactly(length)
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body
                )
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    set_model_builder(None)
    _patch_ai_config(monkeypatch, provider="openai", api_key="k", base_url=f"http://127.0.0.1:{port}/v1")
    monkeypatch.setattr(metering, "STRICT_UNMETERED", False)
    monkeypatch.setattr(metering, "_flag_unmetered", lambda usage: None)
    try:
        for _ in range(20):
            assert await client_mod.generate(model_name="m", user_prompt="hello") == "hi"
    finally:
        server.close()
    assert accepted == 1


# ── streaming: first delta right away, the rest batched ────────────────────


async def _deltas(*items):
    """Deltas with ``(delay, text)`` pairs: wait ``delay`` seconds, then yield."""
    for delay, text in items:
        if delay:
            await asyncio.sleep(delay)
        yield text


async def _collect(gen):
    out, stamps = [], []
    start = time.monotonic()
    async for chunk in gen:
        out.append(chunk)
        stamps.append(time.monotonic() - start)
    return out, stamps


async def test_first_delta_is_not_held_back():
    out, stamps = await _collect(client_mod.first_then_batched(_deltas((0, "Hel"), (0.3, "lo")), window=0.2))
    assert out == ["Hel", "lo"]
    assert stamps[0] < 0.05  # pydantic-ai's debounce held it for the whole window


async def test_later_deltas_are_joined_per_window():
    deltas = _deltas((0, "a"), (0, "b"), (0, "c"), (0.01, "d"), (0.3, "e"))
    out, _ = await _collect(client_mod.first_then_batched(deltas, window=0.1))
    assert out == ["a", "bcd", "e"]


async def test_a_steady_trickle_still_flushes_every_window():
    # Deltas keep arriving faster than the window, so the window never times
    # out waiting: chunks are cut when it has passed.
    deltas = _deltas((0, "x"), *[(0.02, str(i)) for i in range(10)])
    out, _ = await _collect(client_mod.first_then_batched(deltas, window=0.05))
    assert out[0] == "x" and "".join(out) == "x0123456789"
    assert 2 < len(out) < 11


async def test_empty_and_single_streams():
    assert (await _collect(client_mod.first_then_batched(_deltas(), window=0.1)))[0] == []
    assert (await _collect(client_mod.first_then_batched(_deltas((0, "only")), window=0.1)))[0] == ["only"]


async def test_stream_errors_reach_the_caller():
    async def broken():
        yield "a"
        yield "b"
        raise RuntimeError("upstream died")

    seen = []
    with pytest.raises(RuntimeError, match="upstream died"):
        async for chunk in client_mod.first_then_batched(broken(), window=0.05):
            seen.append(chunk)
    assert seen[0] == "a"


async def test_closing_early_cancels_the_pending_read():
    cancelled = asyncio.Event()

    async def slow():
        yield "a"
        try:
            await asyncio.sleep(10)
            yield "never"
        except asyncio.CancelledError:
            cancelled.set()
            raise

    gen = client_mod.first_then_batched(slow(), window=0.05)
    assert await anext(gen) == "a"
    reader = asyncio.ensure_future(anext(gen))
    await asyncio.sleep(0.02)  # the generator is now waiting on the next delta
    reader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reader
    await gen.aclose()
    assert cancelled.is_set()


async def test_generate_stream_sends_the_first_delta_alone(monkeypatch):
    async def stream_fn(messages, info):
        for piece in ("Hello", " wor", "ld"):
            yield piece

    monkeypatch.setattr(client_mod, "build_model", lambda *a, **k: FunctionModel(stream_function=stream_fn))
    chunks = [c async for c in client_mod.generate_stream(model_name="m", user_prompt="hi")]
    assert chunks[0] == "Hello"
    assert "".join(chunks) == "Hello world"



# ── warm-up at worker start ────────────────────────────────────────────────


def test_warm_up_builds_the_text_and_embedding_models(monkeypatch):
    built = []
    monkeypatch.setattr(provider_mod, "build_model", lambda name: built.append(("text", name)))
    monkeypatch.setattr(embeddings_mod, "build_embedding_model", lambda: built.append(("embedding",)))
    provider_mod.warm_up()
    assert [b[0] for b in built] == ["text", "embedding"]


def test_warm_up_never_raises(monkeypatch):
    def broken(*args):
        raise provider_mod.AINotConfiguredError("no key")

    monkeypatch.setattr(provider_mod, "build_model", broken)
    monkeypatch.setattr(embeddings_mod, "build_embedding_model", broken)
    provider_mod.warm_up()
