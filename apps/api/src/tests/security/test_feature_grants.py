"""Feature grants (src/security/features_utils/grants.py): one feature given to
an org beyond its plan from the backoffice. Every plan gate must honour a live
grant and ignore an expired or malformed one."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from src.security.features_utils.grants import (
    GRANTABLE_FEATURES,
    get_grant,
    grant_expired,
    grant_key,
    is_grantable,
    is_granted,
    keys_for_grant,
    saas_grant,
)
from src.security.features_utils.plans import FEATURE_PLAN_REQUIREMENTS
from src.security.features_utils.resolve import (
    GATE_ONLY_FEATURES,
    WEB_FEATURE_ALIASES,
    resolve_all_features,
    resolve_feature,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def _cfg(plan="pro", **overrides):
    return {"config_version": "2.0", "plan": plan, "overrides": overrides}


@pytest.fixture
def saas():
    with (
        patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"),
        patch("src.core.deployment_mode.get_deployment_mode", return_value="saas"),
    ):
        yield


class TestGrantHelper:
    def test_live_grant(self):
        assert is_granted(_cfg(sso={"force_enabled": True}), "sso")

    def test_only_literal_true_counts(self):
        for value in ("true", 1, "yes", None, False, {}):
            assert not is_granted(_cfg(sso={"force_enabled": value}), "sso"), value

    def test_entry_must_be_a_dict(self):
        assert not is_granted(_cfg(sso=True), "sso")
        assert not is_granted({"config_version": "2.0", "overrides": ["sso"]}, "sso")

    def test_expiry(self):
        future = (NOW + timedelta(days=1)).isoformat()
        past = (NOW - timedelta(seconds=1)).isoformat()
        assert is_granted(_cfg(sso={"force_enabled": True, "expires_at": future}), "sso", now=NOW)
        assert not is_granted(_cfg(sso={"force_enabled": True, "expires_at": past}), "sso", now=NOW)
        assert grant_expired(_cfg(sso={"force_enabled": True, "expires_at": past}), "sso", now=NOW)
        assert not grant_expired(_cfg(sso={"force_enabled": True}), "sso", now=NOW)
        assert not grant_expired(_cfg(), "sso", now=NOW)

    def test_expiry_formats(self):
        assert is_granted(_cfg(sso={"force_enabled": True, "expires_at": "2027-01-01T00:00:00Z"}), "sso", now=NOW)
        # Naive timestamps are read as UTC.
        assert is_granted(_cfg(sso={"force_enabled": True, "expires_at": "2027-01-01T00:00:00"}), "sso", now=NOW)
        assert is_granted(_cfg(sso={"force_enabled": True, "expires_at": None}), "sso", now=NOW)
        assert is_granted(_cfg(sso={"force_enabled": True, "expires_at": ""}), "sso", now=NOW)

    def test_unreadable_expiry_is_expired_not_permanent(self):
        assert not is_granted(_cfg(sso={"force_enabled": True, "expires_at": "soon"}), "sso", now=NOW)
        assert not is_granted(_cfg(sso={"force_enabled": True, "expires_at": 1767225600}), "sso", now=NOW)

    def test_v1_and_bad_configs_never_grant(self):
        assert not is_granted({"config_version": "1.0", "overrides": {"sso": {"force_enabled": True}}}, "sso")
        for config in (None, "x", [], {}):
            assert not is_granted(config, "sso")

    def test_aliases(self):
        assert grant_key("api_tokens") == "api" and grant_key("api_access") == "api"
        assert grant_key("course_analytics") == "analytics_advanced"
        assert set(keys_for_grant("api")) == {"api", "api_tokens", "api_access"}
        cfg = _cfg(plan="standard", api={"force_enabled": True})
        for key in ("api", "api_tokens", "api_access"):
            assert is_granted(cfg, key), key
        # A grant stored under the alias itself (older data) still counts.
        assert is_granted(_cfg(api_tokens={"force_enabled": True}), "api_tokens")

    def test_get_grant_returns_entry(self):
        entry = {"force_enabled": True, "granted_at": "2026-12-18T10:00:00+00:00"}
        assert get_grant(_cfg(sso=entry), "sso") == entry

    def test_saas_grant_only_in_saas(self):
        cfg = _cfg(sso={"force_enabled": True})
        for mode, expected in (("saas", True), ("ee", False), ("oss", False)):
            with patch("src.core.deployment_mode.get_deployment_mode", return_value=mode):
                assert saas_grant(cfg, "sso") is expected

    def test_every_grantable_feature_is_a_plan_feature(self):
        for feature in GRANTABLE_FEATURES:
            assert any(k in FEATURE_PLAN_REQUIREMENTS for k in keys_for_grant(feature)), feature
            assert is_grantable(feature)
        assert is_grantable("api_tokens")
        # Nothing on every plan is grantable.
        for feature in ("courses", "assignments", "messaging", "ai", "folders"):
            assert feature not in GRANTABLE_FEATURES
            assert not is_grantable(feature)


class TestResolverHonoursGrants:
    @pytest.mark.parametrize("feature", [f for f in GRANTABLE_FEATURES])
    def test_free_org_with_grant_has_every_grantable_feature(self, saas, feature):
        cfg = _cfg(plan="free", **{feature: {"force_enabled": True}})
        state = resolve_feature(feature, cfg, 0)
        assert state["available"] is True, feature
        assert state["enabled"] is True, feature
        assert state.get("granted") is True

    @pytest.mark.parametrize("feature", [f for f in GRANTABLE_FEATURES])
    def test_free_org_without_grant_is_locked(self, saas, feature):
        state = resolve_feature(feature, _cfg(plan="free"), 0)
        assert state["available"] is False, feature
        assert "granted" not in state

    def test_expired_grant_locks_again(self, saas):
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        cfg = _cfg(plan="pro", sso={"force_enabled": True, "expires_at": past})
        assert resolve_feature("sso", cfg, 0)["available"] is False

    def test_grant_on_included_feature_is_not_flagged(self, saas):
        state = resolve_feature("sso", _cfg(plan="business", sso={"force_enabled": True}), 0)
        assert state["available"] is True and "granted" not in state

    def test_gate_only_keys_follow_the_plan(self, saas):
        """Keys with no plan feature config (certifications, custom domains...)
        used to resolve as unavailable on every plan."""
        for feature in GATE_ONLY_FEATURES:
            required = FEATURE_PLAN_REQUIREMENTS[feature]
            assert resolve_feature(feature, _cfg(plan="enterprise"), 0)["available"] is True, feature
            state = resolve_feature(feature, _cfg(plan=required), 0)
            assert state["available"] is True, (feature, required)

    def test_resolve_all_adds_gate_keys_and_aliases_in_saas(self, saas):
        resolved = resolve_all_features(_cfg(plan="standard", api={"force_enabled": True}), 0)
        for feature in GATE_ONLY_FEATURES:
            assert feature in resolved, feature
        for alias, target in WEB_FEATURE_ALIASES.items():
            assert resolved[alias] == resolved[target]
        assert resolved["api"]["available"] is True
        assert resolved["api_tokens"]["available"] is True
        assert resolved["api_access"]["available"] is True
        assert resolved["certifications"]["available"] is False

    def test_resolve_all_unchanged_self_hosted(self):
        for mode in ("ee", "oss"):
            with patch("src.security.features_utils.resolve.get_deployment_mode", return_value=mode):
                resolved = resolve_all_features(_cfg(plan="free"), 0)
            for feature in (*GATE_ONLY_FEATURES, *WEB_FEATURE_ALIASES):
                assert feature not in resolved, (mode, feature)

    def test_staff_kill_switch_still_applies_to_a_grant(self, saas):
        cfg = {**_cfg(plan="free", boards={"force_enabled": True}), "admin_toggles": {"boards": {"disabled": True}}}
        state = resolve_feature("boards", cfg, 0)
        assert state["available"] is True and state["enabled"] is False and state["disabled_by"] == "platform"

    def test_org_toggle_still_applies_to_a_grant(self, saas):
        cfg = {**_cfg(plan="free", boards={"force_enabled": True}), "admin_toggles": {"boards": {"org_disabled": True}}}
        state = resolve_feature("boards", cfg, 0)
        assert state["enabled"] is False and state["disabled_by"] == "org"


class _Cfg:
    def __init__(self, config):
        self.config = config


class TestPlanGates:
    async def _entitled(self, config, feature, plan):
        from src.security.features_utils import plan_check

        with patch(
            "src.services.orgs.org_config_lookup.get_session_org_config",
            new=AsyncMock(return_value=_Cfg(config)),
        ):
            return await plan_check._entitled(1, plan, FEATURE_PLAN_REQUIREMENTS.get(feature), None, feature)

    async def test_router_gate_honours_alias_grant(self):
        cfg = _cfg(plan="standard", api={"force_enabled": True})
        assert await self._entitled(cfg, "api_tokens", "standard") is True
        assert await self._entitled(_cfg(plan="standard"), "api_tokens", "standard") is False

    async def test_router_gate_refuses_expired_or_malformed(self):
        past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        assert await self._entitled(_cfg(plan="pro", sso={"force_enabled": True, "expires_at": past}), "sso", "pro") is False
        assert await self._entitled(_cfg(plan="pro", sso={"force_enabled": "true"}), "sso", "pro") is False

    async def test_plan_or_grant(self):
        from src.security.features_utils import plan_check

        cfg = _cfg(plan="standard", api={"force_enabled": True})
        with (
            patch.object(plan_check, "get_org_plan", new=AsyncMock(return_value="standard")),
            patch("src.services.orgs.org_config_lookup.get_session_org_config", new=AsyncMock(return_value=_Cfg(cfg))),
            patch("src.core.deployment_mode.get_deployment_mode", return_value="saas"),
            patch("src.security.features_utils.plans.get_deployment_mode", create=True, return_value="saas"),
        ):
            assert await plan_check.plan_or_grant(1, "standard", "webhooks", None) is True
            assert await plan_check.plan_or_grant(1, "pro", "api_tokens", None) is True
            assert await plan_check.plan_or_grant(1, "pro", "webhooks", None) is False

    def test_plan_overview_perk_entry_honours_grant(self):
        from src.services.orgs.plan_overview import _perk_entry

        entry = _perk_entry(
            "custom_domain",
            "saas",
            "free",
            None,
            _cfg(plan="free", custom_domains={"force_enabled": True}),
        )
        assert entry["state"] == "addon"
        assert entry["enabled"] is True
        assert entry["upgrade_plan"] is None

    async def test_downgrade_pause_drip_skips_when_granted(self):
        from src.services.plans.downgrade import _pause_drip

        with patch("src.security.features_utils.plan_check.org_grant", new=AsyncMock(return_value=True)):
            assert await _pause_drip(None, 1, "free") == []

    async def test_check_feature_access_honours_grant(self):
        """versioning / podcasts use the older usage.check_feature_access gate."""
        from src.db.organization_config import OrganizationConfig
        from src.security.features_utils import usage

        def org_config(config):
            return OrganizationConfig(org_id=1, config=config, creation_date="", update_date="")

        with (
            patch.object(usage, "_is_non_saas", return_value=False),
            patch("src.security.features_utils.plans.get_deployment_mode", create=True, return_value="saas"),
            patch("src.core.deployment_mode.get_deployment_mode", return_value="saas"),
        ):
            with patch.object(usage, "_get_org_config", new=AsyncMock(return_value=org_config(_cfg(plan="standard")))):
                with pytest.raises(HTTPException) as exc:
                    await usage.check_feature_access("versioning", 1, None)
                assert exc.value.status_code == 403
            granted = org_config(_cfg(plan="standard", versioning={"force_enabled": True}))
            with patch.object(usage, "_get_org_config", new=AsyncMock(return_value=granted)):
                assert await usage.check_feature_access("versioning", 1, None) is True
