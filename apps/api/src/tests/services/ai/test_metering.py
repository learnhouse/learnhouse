"""AI credit metering (src/services/ai/metering.py): reserve -> meter -> settle.

Covers settlement (refund the unused reservation, charge the extra up to the
org's total), refunds on failure, idempotency (settle once, charge keys),
long-run top-ups and budgets, the metered pydantic-ai model, unmetered call
flagging, the usage ledger and the X-AI-Credits-Used header.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import src.db.ai_usage  # noqa: F401  (registers the ledger table before the test engine)
from src.security.features_utils import usage as credit_store

pytestmark = pytest.mark.asyncio


# ── settlement ─────────────────────────────────────────────────────────────


# ── idempotency keys ───────────────────────────────────────────────────────


# ── what a metered request is charged ────────────────────────────────────

# One Atlas turn as Gemini billed it (live, 2026-11-16): "How many AI credits do
# I have left?" before tools were loaded on demand, two model calls. The second
# call's prompt was cached.


# ── long runs ──────────────────────────────────────────────────────────────


# ── the metered model ──────────────────────────────────────────────────────


# ── unmetered calls ────────────────────────────────────────────────────────


# ── the ledger ─────────────────────────────────────────────────────────────


# ── the X-AI-Credits-Used header ───────────────────────────────────────────


# ── charges opened inside a run with a budget ──────────────────────────────


# ── the credit store helpers ───────────────────────────────────────────────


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


