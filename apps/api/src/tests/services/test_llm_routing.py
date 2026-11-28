"""Model routing hook (src/services/ai/llm/routing.py), the metering usage
hook, and the cost override it can set."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.services.ai import metering, pricing
from src.services.ai.llm import client as client_mod
from src.services.ai.llm import provider as provider_mod
from src.services.ai.llm import routing


def _cfg(monkeypatch, **overrides):
    fields = {"provider": "google", "api_key": "g-key", "base_url": None, "gemini_api_key": None}
    fields.update(overrides)
    cfg = SimpleNamespace(**fields)
    monkeypatch.setattr(provider_mod, "get_learnhouse_config", lambda: SimpleNamespace(ai_config=cfg, site_name="LH"))


@pytest.fixture(autouse=True)
def no_hooks():
    previous_builder, previous_hook = routing.get_model_builder(), metering.get_usage_hook()
    routing.set_model_builder(None)
    metering.set_usage_hook(None)
    yield
    routing.set_model_builder(previous_builder)
    metering.set_usage_hook(previous_hook)


# ── routing hook ─────────────────────────────────────────────────────────────


def test_no_builder_builds_the_requested_model(monkeypatch):
    _cfg(monkeypatch)
    model = provider_mod.build_model("gemini-3.5-flash")
    assert type(model.wrapped).__name__ == "GoogleModel"
    assert routing.build_routed_model("gemini-3.5-flash") is None


def test_builder_gets_the_active_feature_and_its_model_is_metered(monkeypatch):
    from pydantic_ai.models.test import TestModel

    _cfg(monkeypatch)
    seen = []
    inner = TestModel()

    def builder(model_name, feature):
        seen.append((model_name, feature))
        return routing.RoutedModel(model=inner, price_name="vendor/picked-model")

    routing.set_model_builder(builder)
    with metering.use_meter(metering.Meter(feature="atlas_chat", org_id=1)):
        model = provider_mod.build_model("gemini-3.5-flash")
    assert seen == [("gemini-3.5-flash", "atlas_chat")]
    assert model.wrapped is inner and model.price_name == "vendor/picked-model"


def test_builder_returning_none_keeps_the_configured_provider(monkeypatch):
    _cfg(monkeypatch)
    routing.set_model_builder(lambda name, feature: None)
    assert type(provider_mod.build_model("gemini-3.5-flash", feature="ask_ai").wrapped).__name__ == "GoogleModel"


def test_explicit_feature_wins_over_the_meter(monkeypatch):
    _cfg(monkeypatch)
    seen = []
    routing.set_model_builder(lambda name, feature: seen.append(feature) or None)
    with metering.use_meter(metering.Meter(feature="atlas", org_id=1)):
        provider_mod.build_model("gemini-3.1-flash-lite", feature="translation")
    assert seen == ["translation"]


def test_a_broken_builder_never_breaks_ai(monkeypatch):
    _cfg(monkeypatch)

    def broken(model_name, feature):
        raise RuntimeError("bad config")

    routing.set_model_builder(broken)
    assert routing.build_routed_model("gemini-3.5-flash", "ask_ai") is None
    assert type(provider_mod.build_model("gemini-3.5-flash").wrapped).__name__ == "GoogleModel"


def test_active_feature_without_meter():
    assert routing.active_feature() is None


def test_build_native_model_is_the_configured_provider_unmetered(monkeypatch):
    _cfg(monkeypatch)
    assert type(provider_mod.build_native_model("gemini-3.5-flash")).__name__ == "GoogleModel"


async def test_generate_passes_the_feature(monkeypatch):
    calls = []

    def fake_build(name, *, feature=None):
        calls.append((name, feature))
        raise RuntimeError("stop")

    monkeypatch.setattr(client_mod, "build_model", fake_build)
    with pytest.raises(RuntimeError):
        await client_mod.generate(model_name="m", user_prompt="hi", feature="translation")
    with pytest.raises(RuntimeError):
        async for _ in client_mod.generate_stream(model_name="m", user_prompt="hi", feature="ask_ai"):
            pass
    assert calls == [("m", "translation"), ("m", "ask_ai")]


# ── billing ──────────────────────────────────────────────────────────────────


def test_cost_override_is_billed_instead_of_the_price_table():
    u = pricing.Usage(model="gemini-3.5-flash", input_tokens=1000, output_tokens=100, cost_usd_override=0.0123)
    assert pricing.cost_usd(u) == pytest.approx(0.0123)
    # Planning prices stay a price-table question.
    assert pricing.cost_usd(u, planning=True) != pytest.approx(0.0123)
    assert pricing.cost_usd(pricing.Usage(model="m", cost_usd_override=-1)) == 0.0
    assert pricing.Usage(model="m", cost_usd_override=0.5).as_dict()["cost_usd_override"] == 0.5


def test_register_model_prices():
    pricing.register_model_prices({"Vendor/New-Model": pricing.ModelPrice(input=1.0, output=2.0)})
    assert pricing.price_for("vendor/new-model").output == 2.0


def _metered(price_name="vendor/model"):
    from pydantic_ai.models.test import TestModel

    return metering.MeteredModel(TestModel(), price_name=price_name)


def test_usage_hook_sees_every_billed_call():
    seen, recorded = [], []

    def hook(usage, provider_name, details):
        seen.append((usage.model, provider_name, details))
        usage.cost_usd_override = 0.0004

    metering.set_usage_hook(hook)
    with patch.object(metering, "record_usage", side_effect=recorded.append):
        _metered()._record("vendor/answered", SimpleNamespace(input_tokens=10, output_tokens=5), {"cost": 1}, "gw")
    assert seen == [("vendor/answered", "gw", {"cost": 1})]
    assert recorded[0].cost_usd_override == pytest.approx(0.0004)


def test_no_hook_and_a_broken_hook_still_record():
    recorded = []
    usage = SimpleNamespace(input_tokens=10, output_tokens=5)
    with patch.object(metering, "record_usage", side_effect=recorded.append):
        _metered()._record(None, usage)
        metering.set_usage_hook(lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
        _metered()._record(None, usage)
    assert len(recorded) == 2 and all(u.cost_usd_override is None for u in recorded)


async def test_metered_model_passes_provider_name_and_details_on_both_paths():
    seen = []
    metering.set_usage_hook(lambda usage, provider_name, details: seen.append(provider_name))
    with patch.object(metering, "record_usage"):
        from pydantic_ai.messages import ModelRequest, UserPromptPart
        from pydantic_ai.models import ModelRequestParameters

        model = _metered()
        msgs = [ModelRequest(parts=[UserPromptPart(content="hi")])]
        await model.request(msgs, None, ModelRequestParameters())
        async with model.request_stream(msgs, None, ModelRequestParameters()) as stream:
            async for _ in stream:
                pass
    # TestModel names its provider "test".
    assert seen == ["test", "test"]


def test_gemini_tool_calls_use_auto_not_validated(monkeypatch):
    # VALIDATED mode made every Gemini request with a big tool menu take 20-60 s.
    from pydantic_ai.tools import ToolDefinition

    _cfg(monkeypatch)
    raw = provider_mod.build_native_model("gemini-3.5-flash")
    assert raw.profile.get("google_supports_strict_tool_definition") is False
    tool = ToolDefinition(name="list_members", parameters_json_schema={"type": "object", "properties": {}})
    config = raw._function_calling_config({"list_members": tool}, "auto", [])
    assert str(config["mode"]).endswith("AUTO")
    assert provider_mod._google_profile("not-a-gemini-model")["google_supports_strict_tool_definition"] is False
