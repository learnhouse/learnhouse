"""AI credit metering (src/services/ai/metering.py): reserve -> meter -> settle.

Covers settlement (refund the unused reservation, charge the extra up to the
org's total), refunds on failure, idempotency (settle once, charge keys),
long-run top-ups and budgets, the metered pydantic-ai model, unmetered call
flagging, the usage ledger and the X-AI-Credits-Used header.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic_ai import Agent
from pydantic_ai.models.test import TestModel
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

import src.db.ai_usage  # noqa: F401  (registers the ledger table before the test engine)
from src.db.ai_usage import AIUsageEvent
from src.security.features_utils import usage as credit_store
from src.services.ai import metering, pricing
from src.services.ai.pricing import Usage
from src.tests.services.ai.fake_redis import FakeRedis

pytestmark = pytest.mark.asyncio

BIG = Usage(model="gemini-3.1-flash-lite", input_tokens=0, output_tokens=1_000_000)  # $1.50 -> 300 credits


@pytest.fixture
def redis(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(credit_store, "_get_redis_client", lambda: r)
    return r


# ── settlement ─────────────────────────────────────────────────────────────


async def test_charge_settles_to_the_minimum_and_refunds_the_rest(ai_credit_spy):
    async with metering.charge("seo_generation", org_id=1, db=None, estimate=5) as meter:
        assert metering.current_meter() is meter
    assert metering.current_meter() is None
    assert ai_credit_spy.reserved == [(1, 5)]
    assert ai_credit_spy.refunded == [(1, 4)]
    assert meter.credits == 1 and meter.status == "ok"
    assert ai_credit_spy.settled == [meter]


async def test_charge_bills_real_usage_above_the_reservation(ai_credit_spy):
    async with metering.charge("magic_block", org_id=2, db=None) as meter:
        metering.record_usage(BIG)
    assert ai_credit_spy.extra == [(2, 300 - pricing.FEATURES["magic_block"].credits)]
    assert meter.credits == 300 and meter.summary()["credits"] == 300


async def test_settlement_stops_at_the_org_total(ai_credit_spy):
    ai_credit_spy_up_to = MagicMock(return_value=10)
    with patch("src.security.features_utils.usage.charge_ai_credit_up_to", ai_credit_spy_up_to):
        async with metering.charge("magic_block", org_id=2, db=None) as meter:
            metering.record_usage(BIG)
    assert meter.status == "partial"
    assert meter.credits == pricing.FEATURES["magic_block"].credits + 10


async def test_exception_refunds_everything_and_reraises(ai_credit_spy):
    with pytest.raises(RuntimeError):
        async with metering.charge("quiz_generation", org_id=3, db=None, charge_key="job-1") as meter:
            metering.record_usage(BIG)
            raise RuntimeError("model down")
    assert meter.status == "refunded" and meter.credits == 0
    assert ai_credit_spy.refunded == [(3, pricing.FEATURES["quiz_generation"].credits)]
    # The refunded row gets its own ledger key, so a retry can reuse "job-1".
    assert meter.charge_key.startswith("job-1#r")


async def test_keep_on_failure_pays_for_produced_usage(ai_credit_spy):
    meter = await metering.start("atlas_chat", org_id=4, db=None, keep_on_failure=True)
    meter.add(BIG)
    assert await meter.settle(failed=True) == 300
    assert meter.status == "ok"
    # Nothing produced: refunded even with keep_on_failure.
    empty = await metering.start("atlas_chat", org_id=4, db=None, keep_on_failure=True)
    assert await empty.settle(failed=True) == 0


async def test_settle_is_idempotent(ai_credit_spy):
    meter = await metering.start("seo_generation", org_id=1, db=None)
    assert await meter.settle() == 1
    assert await meter.settle(failed=True) == 1
    assert len(ai_credit_spy.settled) == 1


async def test_refused_reservation_charges_nothing(ai_credit_spy):
    ai_credit_spy.reserve_error = HTTPException(status_code=403, detail="AI credit limit reached")
    with pytest.raises(HTTPException):
        async with metering.charge("seo_generation", org_id=1, db=None):
            pass  # pragma: no cover - never entered
    assert ai_credit_spy.settled == []


async def test_zero_estimate_reserves_nothing_and_absorbed_never_charges(ai_credit_spy):
    async with metering.charge("rag_indexing", org_id=1, db=None) as meter:
        metering.record_usage(Usage(model="gemini-embedding-001", input_tokens=10_000))
    assert ai_credit_spy.reserved == [] and meter.credits == 0
    assert meter.cost_usd > 0  # the cost is still recorded for the reports


async def test_max_credits_caps_the_reservation_and_the_charge(ai_credit_spy):
    meter = await metering.start("magic_block", org_id=1, db=None, estimate=50, max_credits=4)
    assert meter.reserved == 4
    meter.add(BIG)
    assert meter.credits_due() == 4


async def test_unknown_feature_fails_before_reserving(ai_credit_spy):
    with pytest.raises(KeyError):
        await metering.start("nope", org_id=1, db=None)
    assert ai_credit_spy.reserved == []


async def test_user_comes_from_the_ai_rate_limit_context(ai_credit_spy):
    from src.services.security.rate_limiting import ai_acting_user

    token = ai_acting_user.set((42, 7))
    try:
        mine = await metering.start("seo_generation", org_id=7, db=None)
        other_org = await metering.start("seo_generation", org_id=8, db=None)
    finally:
        ai_acting_user.reset(token)
    assert mine.user_id == 42 and other_org.user_id is None


# ── idempotency keys ───────────────────────────────────────────────────────


async def test_charge_key_blocks_a_second_charge(redis):
    with patch("src.security.features_utils.usage.reserve_ai_credit", AsyncMock()), \
         patch("src.security.features_utils.usage.ai_credit_limits", AsyncMock(return_value=None)), \
         patch.object(metering, "_write_ledger", AsyncMock()):
        meter = await metering.start("captions", org_id=1, db=None, charge_key="captions:a:t1")
        await meter.settle()
        with pytest.raises(metering.DuplicateCharge) as exc:
            await metering.start("captions", org_id=1, db=None, charge_key="captions:a:t1")
    assert exc.value.status_code == 409


async def test_refund_and_refused_reservation_release_the_key(redis):
    with patch("src.security.features_utils.usage.ai_credit_limits", AsyncMock(return_value=None)), \
         patch.object(metering, "_write_ledger", AsyncMock()), \
         patch("src.security.features_utils.usage.refund_ai_credit", MagicMock()):
        with patch("src.security.features_utils.usage.reserve_ai_credit",
                   AsyncMock(side_effect=HTTPException(status_code=403, detail="out"))):
            with pytest.raises(HTTPException):
                await metering.start("captions", org_id=1, db=None, charge_key="k1")
        with patch("src.security.features_utils.usage.reserve_ai_credit", AsyncMock()):
            meter = await metering.start("captions", org_id=1, db=None, charge_key="k1")
            await meter.settle(failed=True)
            again = await metering.start("captions", org_id=1, db=None, charge_key="k1")
    assert again.charge_key == "k1"


async def test_lock_helpers_survive_a_redis_outage(monkeypatch):
    def boom():
        raise ConnectionError("down")

    monkeypatch.setattr(credit_store, "_get_redis_client", boom)
    metering._take_lock("k")  # no exception: the reservation fails closed instead
    metering._forget_lock("")  # nothing to forget


# ── what a metered request is charged ────────────────────────────────────

# One Atlas turn as Gemini billed it (live, 2026-11-16): "How many AI credits do
# I have left?" before tools were loaded on demand, two model calls. The second
# call's prompt was cached.
TURN_CALLS = [
    Usage(model="gemini-3.6-flash", input_tokens=60_572, output_tokens=69),
    Usage(model="gemini-3.6-flash", input_tokens=60_695, cached_input_tokens=58_539, output_tokens=84),
]


class _Day(pricing.date):
    today_is = pricing.date(2026, 11, 16)

    @classmethod
    def today(cls):
        return cls.today_is


@pytest.fixture
def on_day(monkeypatch):
    monkeypatch.setattr(_Day, "today_is", pricing.date(2026, 11, 16))
    monkeypatch.setattr(pricing, "date", _Day)
    return _Day


async def test_metered_requests_pay_todays_price_not_an_announced_one(on_day):
    meter = metering.Meter(feature="atlas_chat", org_id=1)
    for call in TURN_CALLS:
        meter.add(call)
    # $0.75 / $0.075 cached / $3.75 per 1M today: $0.0520 -> 11 credits (2.1x).
    assert meter.cost_usd == pytest.approx(0.05201, abs=1e-5)
    assert meter.credits_due() == 11
    assert pricing.margin_multiple(11, meter.cost_usd) >= pricing.MARGIN_FLOOR
    # Charging the 2027 price on top of the floor (as before) made it 21: 4x the cost.
    assert pricing.settle_credits("atlas_chat", meter.planning_cost_usd) == 21
    # From the announced date the higher price applies on its own.
    on_day.today_is = pricing.date(2027, 1, 2)
    assert meter.credits_due() == 21


async def test_a_run_is_rounded_once_not_per_model_call(on_day):
    calls = [Usage(model="gemini-3.6-flash", input_tokens=7_000, output_tokens=100)] * 4  # $0.005625 each
    meter = metering.Meter(feature="atlas_chat", org_id=1, minimum=0)
    for call in calls:
        meter.add(call)
    per_call = sum(pricing.credits_for_cost(pricing.cost_usd(c)) for c in calls)
    assert per_call == 8  # 4 x ceil(1.125)
    assert meter.credits_due() == 5  # ceil(4 x 1.125)


async def test_cached_input_is_charged_at_the_cached_rate(on_day):
    cold = metering.Meter(feature="atlas_chat", org_id=1, minimum=0)
    cold.add(Usage(model="gemini-3.6-flash", input_tokens=100_000))
    warm = metering.Meter(feature="atlas_chat", org_id=1, minimum=0)
    warm.add(Usage(model="gemini-3.6-flash", input_tokens=100_000, cached_input_tokens=90_000))
    assert cold.cost_usd == pytest.approx(0.075) and cold.credits_due() == 15
    # 10k at $0.75 + 90k at $0.075 per 1M = $0.01425.
    assert warm.cost_usd == pytest.approx(0.01425) and warm.credits_due() == 3


async def test_settlement_charges_what_is_reported(ai_credit_spy, on_day):
    """The credits a request reports (done.credits / X-AI-Credits-Used) are the
    ones taken from the org: reserved minus refunded plus the extra charged."""
    async with metering.charge("atlas_chat", org_id=1, db=None) as meter:
        for call in TURN_CALLS:
            metering.record_usage(call)
    debited = sum(a for _, a in ai_credit_spy.reserved) - sum(a for _, a in ai_credit_spy.refunded)
    debited += sum(a for _, a in ai_credit_spy.extra)
    assert meter.credits == debited == 11


# ── long runs ──────────────────────────────────────────────────────────────


async def test_top_up_grows_the_reservation_with_the_run(ai_credit_spy):
    meter = await metering.start("atlas_chat", org_id=1, db=None)
    assert meter.next_call_headroom() == 1
    meter.add(BIG)
    headroom = meter.next_call_headroom()
    assert headroom == 300
    await meter.top_up(None, headroom=headroom)
    assert meter.reserved == 600
    await meter.top_up(None)  # already covered: no new reservation
    assert ai_credit_spy.reserved[-1] == (1, 600 - pricing.FEATURES["atlas_chat"].credits)


async def test_top_up_stops_at_the_budget(ai_credit_spy):
    meter = await metering.start("atlas_scheduled", org_id=1, db=None, max_credits=10)
    await meter.top_up(None, headroom=50)  # nothing ran yet: capped, not stopped
    assert meter.reserved == 10
    meter.add(Usage(model="gemini-3.1-flash-lite", output_tokens=10_000))  # 3 credits
    with pytest.raises(metering.BudgetReached):
        await meter.top_up(None, headroom=meter.next_call_headroom() + 20)


async def test_top_up_refuses_when_the_org_is_out_of_credits(ai_credit_spy):
    meter = await metering.start("atlas_chat", org_id=1, db=None)
    meter.add(BIG)
    ai_credit_spy.reserve_error = HTTPException(status_code=403, detail="out")
    with pytest.raises(HTTPException):
        await meter.top_up(None, headroom=1)


# ── the metered model ──────────────────────────────────────────────────────


async def test_metered_model_records_each_request(ai_credit_spy):
    model = metering.MeteredModel(TestModel(custom_output_text="hi"), price_name="gemini-3.1-flash-lite")
    async with metering.charge("seo_generation", org_id=1, db=None) as meter:
        await Agent(model).run("hello")
        async with Agent(model).run_stream("hello again") as run:
            await run.get_output()
    assert len(meter.usages) == 2
    assert all(u.input_tokens > 0 for u in meter.usages)


async def test_metered_model_keeps_the_local_price_name():
    model = metering.MeteredModel(TestModel(), price_name="ollama:llama3")
    meter = metering.Meter(feature="seo_generation", org_id=1)
    with metering.use_meter(meter):
        await Agent(model).run("hello")
    assert meter.usages[0].model == "ollama:llama3"
    assert meter.cost_usd == 0


async def test_streamed_calls_are_metered_too(ai_credit_spy):
    model = metering.MeteredModel(TestModel(custom_output_text="ok"), price_name="m")
    metering.STRICT_UNMETERED = True
    try:
        with pytest.raises(metering.UnmeteredModelCall):
            async with Agent(model).run_stream("x") as run:
                await run.get_output()
    finally:
        metering.STRICT_UNMETERED = False


def test_usage_from_request_usage_splits_image_and_audio():
    u = SimpleNamespace(
        input_tokens=100, output_tokens=1500, cache_read_tokens=10, input_audio_tokens=0,
        output_audio_tokens=0, details={"image_candidates_tokens": 1290, "audio_prompt_tokens": 40},
    )
    got = metering.usage_from_request_usage("gemini-2.5-flash-image", u)
    assert (got.output_tokens, got.image_output_tokens, got.audio_input_tokens, got.cached_input_tokens) == (210, 1290, 40, 10)


def test_usage_from_genai_response():
    detail = lambda mod, n: SimpleNamespace(modality=SimpleNamespace(name=mod), token_count=n)  # noqa: E731
    meta = SimpleNamespace(
        prompt_token_count=120, candidates_token_count=1300, thoughts_token_count=30,
        cached_content_token_count=0,
        candidates_tokens_details=[detail("IMAGE", 1290), detail("TEXT", 10)],
        prompt_tokens_details=[detail("AUDIO", 50)],
    )
    got = metering.usage_from_genai_response("gemini-3.1-flash-lite-image", SimpleNamespace(usage_metadata=meta, model_version=None))
    assert got.model == "gemini-3.1-flash-lite-image"
    assert (got.image_output_tokens, got.output_tokens, got.audio_input_tokens) == (1290, 40, 50)
    empty = metering.usage_from_genai_response("m", SimpleNamespace(usage_metadata=None, model_version="m2"))
    assert empty.model == "m2" and empty.input_tokens == 0


# ── unmetered calls ────────────────────────────────────────────────────────


def test_unmetered_call_is_counted(redis):
    metering.record_usage(Usage(model="gemini-3.1-flash-lite", input_tokens=1_000_000))
    from src.services.ai.usage_reports import unmetered_calls

    rows = unmetered_calls(days=1)
    assert rows == [{"model": "gemini-3.1-flash-lite", "calls": 1, "cost_usd": 0.25}]


def test_unmetered_flagging_survives_redis_errors(monkeypatch):
    monkeypatch.setattr(credit_store, "_get_redis_client", MagicMock(side_effect=ConnectionError))
    metering.record_usage(Usage(model="m"))  # logged, not raised


def test_strict_mode_raises_on_unmetered_calls():
    metering.STRICT_UNMETERED = True
    try:
        with pytest.raises(metering.UnmeteredModelCall):
            metering.record_usage(Usage(model="m"))
    finally:
        metering.STRICT_UNMETERED = False


def test_a_settled_meter_does_not_take_more_usage():
    meter = metering.Meter(feature="seo_generation", org_id=1, settled=True)
    metering.STRICT_UNMETERED = True
    try:
        with metering.use_meter(meter), pytest.raises(metering.UnmeteredModelCall):
            metering.record_usage(Usage(model="m"))
    finally:
        metering.STRICT_UNMETERED = False


def test_use_meter_survives_a_context_switch():
    import contextvars

    cm = metering.use_meter(metering.Meter(feature="seo_generation", org_id=1))
    cm.__enter__()
    # Exited from another context (an async generator closed by another task):
    # the token is foreign there, so it just clears the meter.
    other = contextvars.copy_context()
    other.run(cm.__exit__, None, None, None)
    assert other.run(metering.current_meter) is None
    metering._current.set(None)


# ── the ledger ─────────────────────────────────────────────────────────────


async def test_settlement_writes_a_ledger_row(engine, monkeypatch):
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(metering, "_session_factory", lambda: factory)
    with patch("src.security.features_utils.usage.reserve_ai_credit", AsyncMock()), \
         patch("src.security.features_utils.usage.ai_credit_limits", AsyncMock(return_value=None)), \
         patch("src.security.features_utils.usage.charge_ai_credit_up_to", MagicMock(return_value=10)):
        async with metering.charge("seo_generation", org_id=1, db=None, user_id=5) as meter:
            metering.record_usage(Usage(model="gemini-3.1-flash-lite", input_tokens=1000, output_tokens=2000))
            metering.record_usage(Usage(model="gemini-3.1-flash-lite", input_tokens=10, output_tokens=0))
    async with factory() as session:
        row = (await session.execute(select(AIUsageEvent))).scalars().one()
    assert (row.org_id, row.user_id, row.feature, row.credits, row.status) == (1, 5, "seo_generation", meter.credits, "ok")
    assert row.requests == 2 and row.input_tokens == 1010 and row.output_tokens == 2000
    assert row.models[0]["requests"] == 2
    assert row.cost_micros == round(meter.cost_usd * 1_000_000)


async def test_a_lost_ledger_write_is_only_logged(monkeypatch):
    monkeypatch.setattr(metering, "_session_factory", lambda: MagicMock(side_effect=RuntimeError("db down")))
    await metering._write_ledger(metering.Meter(feature="seo_generation", org_id=1))


def test_default_session_factory_is_the_app_one():
    from src.core.events.database import _async_session_factory

    assert metering._session_factory() is _async_session_factory


# ── the X-AI-Credits-Used header ───────────────────────────────────────────


async def test_credits_used_header(ai_credit_spy):
    from src.core.middleware.ai_credits import AICreditsHeaderMiddleware

    app = FastAPI()
    app.add_middleware(AICreditsHeaderMiddleware)

    @app.get("/ai")
    async def ai_route():
        async with metering.charge("seo_generation", org_id=1, db=None):
            pass
        async with metering.charge("quiz_generation", org_id=1, db=None):
            pass
        return {"ok": True}

    @app.get("/plain")
    async def plain_route():
        return {"ok": True}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        ai = await client.get("/ai")
        plain = await client.get("/plain")
    expected = pricing.FEATURES["seo_generation"].credits + pricing.FEATURES["quiz_generation"].credits
    assert ai.headers["x-ai-credits-used"] == str(expected)
    assert "x-ai-credits-used" not in plain.headers


async def test_header_middleware_passes_other_scopes_through():
    from src.core.middleware.ai_credits import AICreditsHeaderMiddleware

    inner = AsyncMock()
    await AICreditsHeaderMiddleware(inner)({"type": "lifespan"}, None, None)
    inner.assert_awaited_once()


# ── charges opened inside a run with a budget ──────────────────────────────


async def test_nested_charges_count_towards_the_run_budget(ai_credit_spy):
    each = pricing.FEATURES["image_generation"].credits
    run = await metering.start("ask_ai", org_id=1, db=None, max_credits=each * 2 + 1, minimum=1)
    assert run.budget_left == each * 2
    with metering.use_meter(run):
        async with metering.charge("image_generation", org_id=1, db=None) as image:
            # Held while it runs, so another charge can't take the same credits.
            assert image.parent is run and run.spent_elsewhere == each and run.budget_left == each
        assert run.spent_elsewhere == image.credits == each
        # Counting the same charge by hand as well does not count it twice.
        run.elsewhere += image.credits
        assert run.spent_elsewhere == each
        with pytest.raises(RuntimeError):
            async with metering.charge("image_generation", org_id=1, db=None):
                raise RuntimeError("provider down")
        assert run.spent_elsewhere == each  # the failed one was refunded
    run.add(BIG)
    assert run.credits_due() == each + 1  # what is left of the budget
    with pytest.raises(metering.BudgetReached):
        await run.top_up(None)


async def test_a_nested_charge_the_budget_cannot_cover_is_refused(ai_credit_spy):
    each = pricing.FEATURES["image_generation"].credits
    run = await metering.start("ask_ai", org_id=1, db=None, max_credits=each, minimum=1)
    with metering.use_meter(run):
        with pytest.raises(metering.OverBudget) as e:
            await metering.start("image_generation", org_id=1, db=None)
        # Also under a charge of its own that has no budget.
        async with metering.charge("seo_generation", org_id=1, db=None, minimum=0) as inner:
            assert inner.budget_left is None
            with pytest.raises(metering.OverBudget):
                metering.check_budget(each)
        metering.check_budget(0)
    assert e.value.status_code == 403 and "credits left in its budget" in e.value.detail
    assert (1, each) not in ai_credit_spy.reserved
    # A run that has settled holds nobody back.
    await run.settle()
    with metering.use_meter(run):
        assert (await metering.start("image_generation", org_id=1, db=None)).reserved == each


async def test_a_nested_charge_that_cannot_start_holds_nothing(ai_credit_spy):
    run = await metering.start("ask_ai", org_id=1, db=None, max_credits=100, minimum=1)
    ai_credit_spy.reserve_error = HTTPException(403, "AI credits limit reached")
    with metering.use_meter(run), pytest.raises(HTTPException):
        await metering.start("image_generation", org_id=1, db=None)
    assert run.spent_elsewhere == 0


# ── the credit store helpers ───────────────────────────────────────────────


def test_charge_up_to_respects_the_total(redis):
    redis.set("ai_credits_used:1", 95)
    redis.set("ai_credits_purchased:1", 0)
    limits = {"base": 100, "extra": 0, "unlimited": False}
    assert credit_store.charge_ai_credit_up_to(1, 20, limits) == 5
    assert credit_store.charge_ai_credit_up_to(1, 20, limits) == 0
    assert credit_store.charge_ai_credit_up_to(1, 0, limits) == 0
    # Unlimited (or unknown limits): charged in full.
    assert credit_store.charge_ai_credit_up_to(1, 7) == 7
    assert redis.get("ai_credits_used:1") == b"107"


async def test_ai_credit_limits(monkeypatch):
    cfg = SimpleNamespace(config={"config_version": "2.0", "overrides": {"ai": {"extra_limit": 50}}, "cloud": {"plan": "standard"}})
    monkeypatch.setattr(credit_store, "_load_org_config_for_ai", AsyncMock(return_value=cfg))
    monkeypatch.setattr(credit_store, "_is_non_saas", lambda: False)
    monkeypatch.setattr(credit_store, "_get_org_plan", lambda c: "standard")
    monkeypatch.setattr(credit_store, "get_ai_credit_limit", lambda plan: 1000)
    assert await credit_store.ai_credit_limits(1, None) == {"base": 1000, "extra": 50, "unlimited": False}
    monkeypatch.setattr(credit_store, "get_ai_credit_limit", lambda plan: -1)
    assert (await credit_store.ai_credit_limits(1, None))["unlimited"] is True
    cfg.config = {"config_version": "1.0"}
    monkeypatch.setattr(credit_store, "get_ai_credit_limit", lambda plan: 20)
    assert await credit_store.ai_credit_limits(1, None) == {"base": 20, "extra": 0, "unlimited": False}
    monkeypatch.setattr(credit_store, "_is_non_saas", lambda: True)
    assert (await credit_store.ai_credit_limits(1, None))["unlimited"] is True
    monkeypatch.setattr(credit_store, "_load_org_config_for_ai", AsyncMock(return_value=None))
    assert (await credit_store.ai_credit_limits(1, None))["unlimited"] is True


# ── database round trips ───────────────────────────────────────────────────


async def test_a_metered_call_reads_the_org_config_once(db, org, engine, redis, monkeypatch):
    """The gate, the reservation and the settlement limits used to SELECT the
    same config row three times per call, and every Atlas top-up once more."""
    from datetime import datetime

    from sqlalchemy import event

    from src.db.organization_config import OrganizationConfig

    db.add(OrganizationConfig(
        org_id=org.id, config={"config_version": "2.0", "plan": "standard", "admin_toggles": {}, "customization": {}},
        creation_date=str(datetime.now()), update_date=str(datetime.now()),
    ))
    await db.commit()
    db.expunge_all()
    monkeypatch.setattr(credit_store, "_is_non_saas", lambda: False)
    selects: list[str] = []

    def count(conn, cursor, statement, params, context, executemany):
        if "organizationconfig" in statement.lower():
            selects.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        meter = await metering.start("ask_ai", org_id=org.id, db=db)
        assert meter.reserved == pricing.FEATURES["ask_ai"].credits
        assert len(selects) == 1
        meter.add(BIG)
        await meter.top_up(db, headroom=5)
        assert meter.reserved > pricing.FEATURES["ask_ai"].credits
        assert len(selects) == 1
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
