from unittest.mock import Mock, patch

from src.security.features_utils.resolve import (
    _fetch_purchased_extras,
    _get_admin_toggle,
    _get_overrides,
    _get_plan_from_config,
    _get_purchased_extra,
    resolve_all_features,
    resolve_feature,
)


class TestFeatureResolve:
    def test_config_extractors_cover_v1_v2_shapes(self):
        v2_config = {
            "config_version": "2.0",
            "plan": "pro",
            "admin_toggles": {
                "boards": {"disabled": True},
            },
            "overrides": {
                "members": {"extra_limit": 7},
            },
        }
        v1_config = {
            "cloud": {"plan": "standard"},
            "features": {
                "boards": {
                    "enabled": False,
                    "copilot_enabled": True,
                    "signup_mode": "invite",
                }
            },
        }

        assert _get_plan_from_config(v2_config) == "pro"
        assert _get_plan_from_config(v1_config) == "standard"
        assert _get_admin_toggle(v2_config, "boards") == {"disabled": True}
        assert _get_admin_toggle(v1_config, "boards") == {
            "disabled": True,
            "copilot_enabled": True,
            "signup_mode": "invite",
        }
        assert _get_overrides(v2_config, "members") == {"extra_limit": 7}
        assert _get_overrides(v1_config, "members") == {}

    def test_purchased_extra_branches(self):
        redis_client = Mock()
        redis_client.get.return_value = b"9"

        with patch(
            "src.core.redis.get_redis_client",
            return_value=redis_client,
        ):
            assert _get_purchased_extra(1, "ai") == 9
            # members/admin_seats no longer have a purchasable pack -> always 0
            assert _get_purchased_extra(2, "members") == 0
            assert _get_purchased_extra(3, "unknown") == 0

        with patch(
            "src.core.redis.get_redis_client",
            side_effect=RuntimeError("boom"),
        ):
            assert _get_purchased_extra(4, "ai") == 0

    def test_always_on_features_and_mode_shortcuts(self):
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="oss"):
            assert resolve_feature("usergroups", {}, 0) == {
                "enabled": True,
                "available": True,
                "limit": 0,
                "required_plan": "standard",
                "disabled_by": None,
                "upgrade_plan": None,
            }

        for mode in ("ee", "oss"):
            with patch(
                "src.security.features_utils.resolve.get_deployment_mode",
                return_value=mode,
            ):
                assert resolve_feature("courses", {}, 0) == {
                    "enabled": True,
                    "available": True,
                    "limit": 0,
                    "required_plan": None,
                    "disabled_by": None,
                    "upgrade_plan": None,
                }

    def test_usergroups_follow_the_plan_on_saas(self):
        """The /usergroups routers need Standard; resolution must say so, or the
        web offers groups to Free orgs and every call comes back 403."""
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"):
            free = resolve_feature("usergroups", {"config_version": "2.0", "plan": "free"}, 0)
            assert free["available"] is False
            assert free["enabled"] is False
            assert free["required_plan"] == "standard"
            assert free["upgrade_plan"] == "standard"

            standard = resolve_feature("usergroups", {"config_version": "2.0", "plan": "standard"}, 0)
            assert standard["available"] is True
            assert standard["enabled"] is True

        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="ee"):
            assert resolve_feature("usergroups", {}, 0)["enabled"] is True

    def test_saas_resolution_covers_overrides_limits_and_admin_toggles(self):
        config = {
            "config_version": "2.0",
            "plan": "free",
            "admin_toggles": {
                "members": {"disabled": False},
                "boards": {"disabled": True},
            },
            "overrides": {
                "members": {"extra_limit": 3},
                "analytics": {"force_enabled": True},
            },
        }

        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"), patch(
            "src.security.features_utils.resolve._get_purchased_extra",
            return_value=4,
        ):
            members = resolve_feature("members", config, org_id=12)
            analytics = resolve_feature("analytics", config, org_id=12)
            boards = resolve_feature("boards", config, org_id=12)
            ai = resolve_feature("ai", {"config_version": "2.0", "plan": "free"}, org_id=0)

        assert members == {
            "enabled": True,
            "available": True,
            "limit": 17,
            "required_plan": None,
            "disabled_by": None,
            "upgrade_plan": None,
        }
        # force_enabled override → available even though the free plan omits it,
        # flagged as a grant so the web drops the upgrade badge.
        assert analytics == {
            "enabled": True,
            "available": True,
            "limit": 0,
            "required_plan": "standard",
            "disabled_by": None,
            "upgrade_plan": None,
            "granted": True,
        }
        # admin-disabled AND not in the (free) plan → unavailable and off.
        assert boards == {
            "enabled": False,
            "available": False,
            "limit": 0,
            # Pricing page: boards are in Pro and up.
            "required_plan": "pro",
            "disabled_by": None,
            "upgrade_plan": "pro",
        }
        # AI is enabled on the free plan (metered by a starter credit allowance),
        # so it resolves as available with a free requirement.
        assert ai == {
            "enabled": True,
            "available": True,
            "limit": 0,
            "required_plan": "free",
            "disabled_by": None,
            "upgrade_plan": None,
        }

    def test_courses_saas_limit_resolution_uses_plan_overrides_and_purchased_extra(self):
        config = {"config_version": "2.0", "plan": "standard"}

        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"), patch(
            "src.security.features_utils.resolve.get_plan_feature_config",
            side_effect=[{"limit": 0}, {"limit": 5}],
        ), patch(
            "src.security.features_utils.resolve._get_overrides",
            return_value={"extra_limit": 2},
        ), patch(
            "src.security.features_utils.resolve._get_purchased_extra",
            return_value=4,
        ):
            unlimited = resolve_feature("courses", config, org_id=12)
            limited = resolve_feature("courses", config, org_id=12)

        assert unlimited == {
            "enabled": True,
            "available": True,
            "limit": 0,
            "required_plan": None,
            "disabled_by": None,
            "upgrade_plan": None,
        }
        assert limited == {
            "enabled": True,
            "available": True,
            "limit": 11,
            "required_plan": None,
            "disabled_by": None,
            "upgrade_plan": None,
        }

    def test_ee_and_oss_mode_shortcuts_cover_admin_toggle_and_ee_only_blocks(self):
        config = {
            "config_version": "2.0",
            "admin_toggles": {
                "analytics": {"disabled": True},
                "boards": {"disabled": False},
            },
        }
        config_allowed = {
            "config_version": "2.0",
            "admin_toggles": {
                "communities": {"disabled": False},
            },
        }

        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="ee"):
            ee_disabled = resolve_feature("analytics", config, org_id=0)

        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="oss"):
            oss_blocked = resolve_feature("sso", config, org_id=0)
            oss_allowed = resolve_feature("communities", config_allowed, org_id=0)

        # EE: available (everything is), but the admin toggle still turned it off.
        assert ee_disabled == {
            "enabled": False,
            "available": True,
            "limit": 0,
            "required_plan": "standard",
            "disabled_by": "platform",
            "upgrade_plan": None,
        }
        # OSS: an EE-only feature is unavailable.
        assert oss_blocked == {
            "enabled": False,
            "available": False,
            "limit": 0,
            "required_plan": "business",
            "disabled_by": None,
            "upgrade_plan": "enterprise",
        }
        assert oss_allowed == {
            "enabled": True,
            "available": True,
            "limit": 0,
            "required_plan": "standard",
            "disabled_by": None,
            "upgrade_plan": None,
        }

    def test_oss_blocks_ee_backed_features_that_no_license_leaves_out(self):
        # Analytics and custom domains have EE-only code (EE routers, the
        # multi-tenant domain resolver), so OSS reports them unavailable...
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="oss"):
            for feature in ("analytics", "custom_domains"):
                state = resolve_feature(feature, {"config_version": "2.0"}, org_id=0)
                assert state["available"] is False
                assert state["enabled"] is False
                assert state["upgrade_plan"] == "enterprise"
        # ...while an EE license that lists features explicitly keeps them:
        # they are not license-gated.
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="ee"), patch(
            "src.security.features_utils.resolve.is_ee_feature_licensed", return_value=False
        ):
            for feature in ("analytics", "custom_domains"):
                state = resolve_feature(feature, {"config_version": "2.0"}, org_id=0)
                assert state["available"] is True
                assert state["enabled"] is True

    def test_paid_plan_feature_cannot_be_admin_disabled(self):
        # A feature INCLUDED in a paid plan must stay enabled even when an admin
        # toggles it off; paying users always keep their plan features.
        base = {"config_version": "2.0", "plan": "pro"}
        toggled_off = {**base, "admin_toggles": {"roles": {"disabled": True}}}

        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"):
            without_toggle = resolve_feature("roles", base, org_id=0)
            with_toggle = resolve_feature("roles", toggled_off, org_id=0)

        # pro includes roles → available, and the admin toggle can't take it away
        assert without_toggle["available"] is True
        assert without_toggle["enabled"] is True
        assert with_toggle["available"] is True
        assert with_toggle["enabled"] is True

    def test_free_plan_feature_can_be_admin_disabled(self):
        # The SAME toggle DOES disable a plan feature on the free plan (the
        # guarantee only protects paying orgs).
        config = {
            "config_version": "2.0",
            "plan": "free",
            "admin_toggles": {"members": {"disabled": True}},
        }
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"):
            members = resolve_feature("members", config, org_id=0)

        assert members["available"] is True   # free plan includes members
        assert members["enabled"] is False    # ...but the admin turned it off

    def test_org_toggle_turns_off_a_paid_plan_feature(self):
        # The org's own choice applies even to a feature its paid plan includes;
        # only the backoffice staff member kill switch is held back by the paid guarantee.
        config = {
            "config_version": "2.0",
            "plan": "pro",
            "admin_toggles": {"boards": {"org_disabled": True, "disabled": True}},
        }
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"):
            boards = resolve_feature("boards", config, org_id=0)

        assert boards["available"] is True
        assert boards["enabled"] is False
        assert boards["disabled_by"] == "org"
        assert boards["upgrade_plan"] is None

    def test_platform_toggle_reported_on_free_plan(self):
        config = {
            "config_version": "2.0",
            "plan": "free",
            "admin_toggles": {"members": {"disabled": True}},
        }
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"):
            members = resolve_feature("members", config, org_id=0)
        assert members["disabled_by"] == "platform"

    def test_org_toggle_in_self_hosted_modes(self):
        config = {"config_version": "2.0", "admin_toggles": {"podcasts": {"org_disabled": True}}}
        for mode in ("ee", "oss"):
            with patch("src.security.features_utils.resolve.get_deployment_mode", return_value=mode):
                podcasts = resolve_feature("podcasts", config, org_id=0)
            assert podcasts["enabled"] is False
            assert podcasts["disabled_by"] == "org"

    def test_locked_feature_reports_the_plan_that_unlocks_it(self):
        with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="saas"):
            standard = {"config_version": "2.0", "plan": "standard"}
            assert resolve_feature("boards", standard, org_id=0)["upgrade_plan"] == "pro"
            assert resolve_feature("live_sessions", standard, org_id=0)["upgrade_plan"] == "business"
            pro = {"config_version": "2.0", "plan": "pro"}
            assert resolve_feature("live_sessions", pro, org_id=0)["upgrade_plan"] == "business"
            assert resolve_feature("communities", standard, org_id=0)["upgrade_plan"] is None
            free = {"config_version": "2.0", "plan": "free"}
            assert resolve_feature("communities", free, org_id=0)["upgrade_plan"] == "standard"
            personal = {"config_version": "2.0", "plan": "personal"}
            assert resolve_feature("paths", personal, org_id=0)["upgrade_plan"] == "pro"

    def test_upgrade_plan_edges(self):
        from src.security.features_utils.plans import get_upgrade_plan

        # Already included: nothing to upgrade to.
        assert get_upgrade_plan("pro", "boards") is None
        # No plan includes it.
        assert get_upgrade_plan("free", "not_a_feature") is None
        # Unknown current plan starts from the bottom of the business line.
        assert get_upgrade_plan("oss", "communities") == "standard"
        # The personal line can move up through the business plans.
        assert get_upgrade_plan("personal-family", "sso") == "business"
        # Business is the first plan that unlocks SSO from the business line.
        assert get_upgrade_plan("pro", "sso") == "business"
        assert get_upgrade_plan("business", "sso") is None

    def test_fetch_purchased_extras_returns_defaults_when_org_id_zero(self):
        result = _fetch_purchased_extras(0)
        assert result == {"ai": 0, "members": 0, "admin_seats": 0}

    def test_fetch_purchased_extras_returns_defaults_when_redis_unavailable(self):
        with patch("src.core.redis.get_redis_client", return_value=None):
            result = _fetch_purchased_extras(5)
        assert result == {"ai": 0, "members": 0, "admin_seats": 0}

    def test_fetch_purchased_extras_returns_values_from_redis(self):
        # Only AI credits remain purchasable; members/admin_seats are always 0
        # (the member-seats pack was retired for active-user overage).
        redis_client = Mock()
        redis_client.get.return_value = b"100"
        with patch("src.core.redis.get_redis_client", return_value=redis_client):
            result = _fetch_purchased_extras(7)
        assert result == {"ai": 100, "members": 0, "admin_seats": 0}
        redis_client.get.assert_called_once_with("ai_credits_purchased:7")

    def test_fetch_purchased_extras_handles_none_redis_values(self):
        redis_client = Mock()
        redis_client.get.return_value = None
        with patch("src.core.redis.get_redis_client", return_value=redis_client):
            result = _fetch_purchased_extras(8)
        assert result == {"ai": 0, "members": 0, "admin_seats": 0}

    def test_fetch_purchased_extras_returns_defaults_on_exception(self):
        with patch("src.core.redis.get_redis_client", side_effect=RuntimeError("redis down")):
            result = _fetch_purchased_extras(9)
        assert result == {"ai": 0, "members": 0, "admin_seats": 0}

    def test_get_purchased_extra_uses_pre_fetched_extras(self):
        extras = {"ai": 42, "members": 10, "admin_seats": 10}
        # No redis call should happen when _extras is provided
        with patch("src.core.redis.get_redis_client") as mock_redis:
            assert _get_purchased_extra(5, "ai", _extras=extras) == 42
            assert _get_purchased_extra(5, "members", _extras=extras) == 10
            assert _get_purchased_extra(5, "unknown_feature", _extras=extras) == 0
            mock_redis.assert_not_called()

    def test_get_purchased_extra_returns_zero_when_org_id_is_zero(self):
        assert _get_purchased_extra(0, "ai") == 0

    def test_get_purchased_extra_returns_zero_when_redis_unavailable(self):
        with patch("src.core.redis.get_redis_client", return_value=None):
            assert _get_purchased_extra(10, "ai") == 0

    def test_resolve_all_features_skips_fetch_when_org_id_zero(self):
        with patch(
            "src.security.features_utils.resolve._fetch_purchased_extras"
        ) as mock_fetch, patch(
            "src.security.features_utils.resolve.resolve_feature",
            return_value={"enabled": True, "limit": 0, "required_plan": None},
        ):
            result = resolve_all_features({"config_version": "2.0"}, org_id=0)
        mock_fetch.assert_not_called()
        assert len(result) == 31

    def test_resolve_all_features_uses_resolve_feature_for_every_entry(self):
        calls = []

        def _fake_resolve(feature: str, config: dict, org_id: int = 0, _extras=None):
            calls.append((feature, config, org_id))
            return {"enabled": True, "limit": 1, "required_plan": None}

        with patch("src.security.features_utils.resolve.resolve_feature", side_effect=_fake_resolve):
            result = resolve_all_features({"config_version": "2.0"}, org_id=9)

        assert list(result) == [
            "ai",
            "analytics",
            "api",
            "assignments",
            "audit_logs",
            "boards",
            "collaboration",
            "folders",
            "communities",
            "courses",
            "live_sessions",
            "lti",
            "members",
            "messaging",
            "paths",
            "payments",
            "playgrounds",
            "podcasts",
            "roles",
            "scorm",
            "sso",
            "usergroups",
            "versioning",
            "scim",
            "required_training",
            "company_seats",
            "newsletter",
            "crm",
            "crm_salesforce",
            "peer_review",
            "xapi",
        ]
        assert len(calls) == 31
        assert calls[0] == ("ai", {"config_version": "2.0"}, 9)
