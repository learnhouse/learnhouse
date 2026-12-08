"""V2 plans: unlimited members, the Business tier, and plan gates that follow
the plan tables (plus Backoffice overrides) with no Pro grace period."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.security.features_utils.plans import (
    ATLAS_REQUIRED_PLAN,
    FEATURE_PLAN_REQUIREMENTS,
    PLAN_LIMITS,
)
from src.security.features_utils.resolve import resolve_feature


def _future(days=30):
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _saas(plan, **extra):
    return {"config_version": "2.0", "plan": plan, **extra}


class TestCatalog:
    def test_paid_plans_include_unlimited_members(self):
        for plan in ("standard", "pro", "business", "enterprise"):
            assert PLAN_LIMITS[plan]["members"] == 0, plan

    def test_admin_seats(self):
        assert [PLAN_LIMITS[p]["admin_seats"] for p in ("standard", "pro", "business")] == [3, 10, 25]

    def test_business_features(self):
        for feature in ("live_sessions", "required_training", "company_seats", "sso", "scim", "lti", "scorm", "audit_logs"):
            assert FEATURE_PLAN_REQUIREMENTS[feature] == "business", feature

    def test_atlas_is_on_every_plan(self):
        assert ATLAS_REQUIRED_PLAN == "free"


class TestNoProGrace:
    def test_resolve_follows_the_plan_for_old_pro_orgs(self):
        """A pre-V2 stamp no longer keeps Business features on Pro."""
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"), patch(
            "src.security.features_utils.resolve._get_purchased_extra", return_value=0
        ):
            stamped = resolve_feature("live_sessions", _saas("pro", legacy_pro_until=_future()), 0)
            business = resolve_feature("live_sessions", _saas("business"), 0)
        assert not stamped["available"] and stamped["upgrade_plan"] == "business"
        assert business["available"]


def _gate(plan, config):
    from src.security.features_utils import plan_check

    return (
        patch.object(plan_check, "_check_mode_bypass", return_value=None),
        patch.object(plan_check, "get_org_plan", AsyncMock(return_value=plan)),
        patch("src.services.orgs.org_config_lookup.get_session_org_config", AsyncMock(return_value=config)),
    )


class TestFeatureGates:
    async def test_old_pro_org_fails_a_business_feature(self):
        from src.security.features_utils import plan_check

        config = SimpleNamespace(config=_saas("pro", legacy_pro_until=_future()))
        a, b, c = _gate("pro", config)
        with a, b, c:
            with pytest.raises(HTTPException) as exc:
                await plan_check.check_org_plan(1, None, "Company seats", object(), feature="company_seats")
        assert exc.value.status_code == 403
        assert "Business plan" in exc.value.detail and "currently on the Pro plan" in exc.value.detail

    async def test_backoffice_override_grants_the_feature(self):
        from src.security.features_utils import plan_check

        config = SimpleNamespace(config=_saas("pro", overrides={"company_seats": {"force_enabled": True}}))
        a, b, c = _gate("pro", config)
        with a, b, c:
            assert await plan_check.check_org_plan(1, None, "Company seats", object(), feature="company_seats") is True

    async def test_override_for_another_feature_or_missing_config(self):
        from src.security.features_utils import plan_check

        config = SimpleNamespace(config=_saas("pro", overrides={"sso": {"force_enabled": True}}))
        for cfg in (config, None, SimpleNamespace(config=None)):
            a, b, c = _gate("pro", cfg)
            with a, b, c:
                with pytest.raises(HTTPException):
                    await plan_check.check_org_plan(1, None, "Live sessions", object(), feature="live_sessions")

    async def test_plan_that_includes_the_feature_passes_without_a_config_read(self):
        from src.security.features_utils import plan_check

        lookup = AsyncMock(return_value=None)
        with patch.object(plan_check, "_check_mode_bypass", return_value=None), patch.object(
            plan_check, "get_org_plan", AsyncMock(return_value="business")
        ), patch("src.services.orgs.org_config_lookup.get_session_org_config", lookup):
            assert await plan_check.check_org_plan(1, None, "Live sessions", object(), feature="live_sessions") is True
        lookup.assert_not_called()

    async def test_without_a_feature_key_the_hierarchy_decides(self):
        from src.security.features_utils import plan_check

        a, b, c = _gate("pro", None)
        with a, b, c:
            assert await plan_check.check_org_plan(1, "pro", "Something", object()) is True
            with pytest.raises(HTTPException):
                await plan_check.check_org_plan(1, "business", "Something", object())

    async def test_router_dependency_by_feature_key(self):
        from starlette.requests import Request

        from src.security.features_utils import plan_check

        dep = plan_check.require_feature_plan("required_training", "Required training")
        request = Request({"type": "http", "path_params": {"org_id": "7"}, "query_string": b"", "headers": []})
        a, b, c = _gate("business", None)
        with a, b, c:
            assert await dep(request, object()) is True
        a, b, c = _gate("pro", SimpleNamespace(config=_saas("pro")))
        with a, b, c:
            with pytest.raises(HTTPException) as exc:
                await dep(request, object())
        assert "Business plan" in exc.value.detail

    def test_upgrade_names_the_cheapest_plan_with_the_feature(self):
        from src.security.features_utils.plan_check import _plan_to_buy, plan_error

        assert _plan_to_buy("standard", "free", feature="boards") == "pro"
        assert _plan_to_buy("standard", "pro", feature="sso") == "business"
        # Already entitled or unknown: fall back to the table, then the given plan.
        assert _plan_to_buy("standard", "enterprise", feature="boards") == "pro"
        assert _plan_to_buy("standard", "free", feature="not_a_feature") == "standard"
        err = plan_error("Boards", None, "standard", feature="boards")
        assert err.status_code == 403 and err.detail.startswith("Boards requires a Pro plan or higher.")


def test_upgrade_message_never_names_a_personal_plan_to_an_org():
    from src.security.features_utils.plan_check import _plan_to_buy

    # A free org gated on a Personal-tier feature is pointed at Standard.
    assert _plan_to_buy("personal", "free") == "standard"
    assert _plan_to_buy("personal-family", "free") == "standard"
    # Creators already on the personal line keep their own ladder.
    assert _plan_to_buy("personal-family", "personal") == "personal-family"
    # Business-line requirements are shown as-is.
    assert _plan_to_buy("pro", "free") == "pro"
    # At or above Standard (or an unknown plan name) the requirement is kept / Standard named.
    assert _plan_to_buy("personal", "enterprise") == "personal"
    assert _plan_to_buy("personal", "mystery") == "standard"
