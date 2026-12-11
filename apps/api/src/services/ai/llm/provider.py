"""Provider-agnostic model factory built on Pydantic AI.

`build_model()` reads the global AI config (provider + api_key + base_url) and returns a
configured Pydantic AI ``Model``. Switching providers is a config change only; no business
logic touches a vendor SDK. Embeddings are handled provider-agnostically in ``embeddings.py``.
"""

from __future__ import annotations

import asyncio
import logging
import weakref
from typing import Any, Callable, TypeVar

from pydantic_ai.models import Model

from config.config import get_learnhouse_config

logger = logging.getLogger(__name__)

P = TypeVar("P")

# Provider clients shared per event loop, keyed by what they were built from.
# A provider owns an HTTP connection pool (Google's also builds two TLS
# contexts, ~6 ms of CPU on the event loop). Built per call, every model and
# embedding request opened a new TCP + TLS connection to the provider and left
# the old pool for the garbage collector. Shared, requests reuse warm
# connections. Keyed by loop because a pool belongs to the loop it runs on.
_shared: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[tuple, Any]]" = weakref.WeakKeyDictionary()
# Distinct providers kept per loop (credentials rarely change; a rotated key
# must not grow the cache without bound).
_SHARED_PER_LOOP = 16


def shared_provider(factory: Callable[..., P], **kwargs: Any) -> P:
    """``factory(**kwargs)``, reused for the same arguments on the running event
    loop. Outside a running loop (sync code, scripts) it builds a new one."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return factory(**kwargs)
    key = (factory, tuple(sorted(kwargs.items())))
    per_loop = _shared.setdefault(loop, {})
    provider = per_loop.get(key)
    if provider is None:
        if len(per_loop) >= _SHARED_PER_LOOP:
            per_loop.clear()
        provider = per_loop[key] = factory(**kwargs)
    return provider

# When no provider is configured we default to Google so existing Gemini-only
# deployments keep working with no config change.
DEFAULT_PROVIDER = "google"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434/v1"

_GOOGLE_ALIASES = {"google", "google-gla", "gemini"}
# Providers that speak the OpenAI Chat Completions API (incl. local/compatible servers).
# `openrouter` has its own branch (it auto-configures its base URL), so it's not listed here.
_OPENAI_ALIASES = {"openai", "openai-compatible", "azure", "together"}


class AINotConfiguredError(Exception):
    """Raised when the configured AI provider is missing its API key."""


def build_model(model_name: str, *, feature: str | None = None) -> Model:
    """Build a Pydantic AI ``Model`` for ``model_name``, metered for AI credits.

    Every request the model makes records its provider usage on the active AI
    charge (see ``src.services.ai.metering``). When a model builder is installed
    (``routing.set_model_builder``), the feature (``feature`` or the active
    charge's) may run on another model instead; see ``routing.py``.
    """
    from src.services.ai.llm.routing import build_routed_model
    from src.services.ai.metering import MeteredModel

    routed = build_routed_model(model_name, feature)
    if routed is not None:
        return MeteredModel(routed.model, price_name=routed.price_name)

    raw = _build_raw_model(model_name)
    provider_id = (getattr(get_learnhouse_config().ai_config, "provider", None) or "").strip().lower()
    # Local models cost nothing per token.
    price_name = f"ollama:{model_name}" if provider_id == "ollama" else model_name
    return MeteredModel(raw, price_name=price_name)


def build_native_model(model_name: str) -> Model:
    """The configured provider's model for ``model_name``, unmetered. For model
    builders that keep the configured provider as a backup."""
    return _build_raw_model(model_name)


def _google_profile(model_name: str) -> dict:
    """Gemini's model profile with schema-validated tool calling off.

    pydantic-ai sends Gemini tool calls in ``VALIDATED`` mode by default, which
    makes the API enforce every tool schema before answering. With a large tool
    menu (Atlas sends dozens of tools) that adds 20-60 s to every request;
    ``AUTO`` answers the same request in about 2 s, and tool arguments are
    still validated by pydantic-ai on our side.
    """
    from pydantic_ai.profiles.google import google_model_profile

    return {**(google_model_profile(model_name) or {}), "google_supports_strict_tool_definition": False}


def _build_raw_model(model_name: str) -> Model:
    """Build a Pydantic AI ``Model`` for ``model_name`` using the global AI config.

    Provider SDKs are imported lazily so an unused/uninstalled provider never breaks import.
    """
    lh_config = get_learnhouse_config()
    cfg = lh_config.ai_config
    # Treat None / empty / whitespace-only as "unset" and fall back to the default provider.
    provider_id = (getattr(cfg, "provider", None) or "").strip().lower() or DEFAULT_PROVIDER
    api_key = getattr(cfg, "api_key", None)
    base_url = getattr(cfg, "base_url", None) or None  # treat "" as unset

    # Ollama (and other local OpenAI-compatible servers) need no real key.
    if provider_id == "ollama":
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.ollama import OllamaProvider

        return OpenAIChatModel(
            model_name,
            provider=shared_provider(OllamaProvider, base_url=base_url or DEFAULT_OLLAMA_BASE_URL),
        )

    # AWS Bedrock: credentials come from the standard AWS chain (env vars, IAM role, or
    # `~/.aws` profile) + AWS_REGION, so no LEARNHOUSE_AI_API_KEY is required. If one is set
    # it is passed through as a Bedrock API key. Model names are Bedrock model IDs, e.g.
    # "anthropic.claude-sonnet-4-5-20250929-v1:0" or "us.anthropic.claude-...".
    if provider_id == "bedrock":
        from pydantic_ai.models.bedrock import BedrockConverseModel
        from pydantic_ai.providers.bedrock import BedrockProvider

        provider_kwargs = {}
        if api_key:
            provider_kwargs["api_key"] = api_key
        return BedrockConverseModel(model_name, provider=shared_provider(BedrockProvider, **provider_kwargs))

    # The google provider falls back to the legacy gemini_api_key so upgrades are seamless.
    if provider_id in _GOOGLE_ALIASES and not api_key:
        api_key = getattr(cfg, "gemini_api_key", None)

    if not api_key:
        raise AINotConfiguredError(
            "AI provider API key not configured (set LEARNHOUSE_AI_API_KEY)"
        )

    if provider_id in _GOOGLE_ALIASES:
        from pydantic_ai.models.google import GoogleModel
        from pydantic_ai.providers.google import GoogleProvider

        return GoogleModel(
            model_name, provider=shared_provider(GoogleProvider, api_key=api_key), profile=_google_profile(model_name)
        )

    # OpenRouter: an OpenAI-compatible gateway to many models. Its provider auto-configures
    # the base URL, so users only set provider + api_key + a model slug (e.g.
    # "anthropic/claude-sonnet-4-5", "openai/gpt-4o-mini"). app_title gives dashboard attribution.
    if provider_id == "openrouter":
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openrouter import OpenRouterProvider

        return OpenAIChatModel(
            model_name,
            provider=shared_provider(
                OpenRouterProvider,
                api_key=api_key,
                app_title=getattr(lh_config, "site_name", None) or "LearnHouse",
            ),
        )

    if provider_id in _OPENAI_ALIASES:
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        return OpenAIChatModel(
            model_name, provider=shared_provider(OpenAIProvider, api_key=api_key, base_url=base_url)
        )

    if provider_id == "anthropic":
        from pydantic_ai.models.anthropic import AnthropicModel
        from pydantic_ai.providers.anthropic import AnthropicProvider

        return AnthropicModel(model_name, provider=shared_provider(AnthropicProvider, api_key=api_key))

    # DeepSeek (Chinese): OpenAI-compatible; provider auto-configures api.deepseek.com.
    if provider_id == "deepseek":
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.deepseek import DeepSeekProvider

        return OpenAIChatModel(model_name, provider=shared_provider(DeepSeekProvider, api_key=api_key))

    # Moonshot AI / Kimi (Chinese): OpenAI-compatible; auto-configures api.moonshot.ai.
    if provider_id in ("moonshot", "moonshotai", "kimi"):
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.moonshotai import MoonshotAIProvider

        return OpenAIChatModel(model_name, provider=shared_provider(MoonshotAIProvider, api_key=api_key))

    if provider_id == "mistral":
        from pydantic_ai.models.mistral import MistralModel
        from pydantic_ai.providers.mistral import MistralProvider

        return MistralModel(model_name, provider=shared_provider(MistralProvider, api_key=api_key))

    raise AINotConfiguredError(f"Unsupported AI provider '{provider_id}'")


def warm_up() -> None:
    """Build the configured text and embedding models once when a worker
    starts, off the event loop. Importing the provider SDKs and model modules
    takes ~0.6 s per provider (OpenRouter and Google each), which the first AI
    request a new worker served used to wait for. Never raises."""
    from src.services.ai.llm.embeddings import build_embedding_model
    from src.services.ai.llm.tiers import model_for_tier

    for build in (lambda: build_model(model_for_tier("standard")), build_embedding_model):
        try:
            build()
        except Exception:
            logger.debug("ai: warm-up skipped a model", exc_info=True)
