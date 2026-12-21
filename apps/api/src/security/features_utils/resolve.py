"""
Central feature resolution logic (v2 config).

4-layer resolution: deployment mode → plan config → overrides → purchased packs → admin toggles.
"""

from src.core.deployment_mode import get_deployment_mode, EE_ONLY_FEATURES, OSS_BLOCKED_FEATURES, is_ee_feature_licensed
from src.security.features_utils.grants import is_granted
from src.security.features_utils.plans import (
    FEATURE_PLAN_REQUIREMENTS,
    get_plan_feature_config,
    get_upgrade_plan,
    is_paying_plan,
    plan_includes,
)


# Features an org admin can turn on/off from its Features settings.
ORG_TOGGLEABLE_FEATURES = {
    "boards", "communities", "folders", "live_sessions", "paths", "payments",
    "playgrounds", "podcasts", "newsletter",
}

# Features that are always on (no admin toggle, cannot be disabled).
# User groups are not: they need the Standard plan (require_plan_for_usergroups
# on the /usergroups routers), and resolving them as always-on made the web
# offer them to Free orgs only for every call to come back 403.
ALWAYS_ON_FEATURES = {"courses", "assignments"}

# Always-on features that have plan-based limits (not unlimited). These are
# always enabled but their limit comes from the plan config. Every always-on
# feature has one today.
ALWAYS_ON_WITH_LIMITS = {"courses", "assignments"}

# All known features
ALL_FEATURES = [
    "ai", "analytics", "api", "assignments", "audit_logs", "boards", "collaboration",
    "folders", "communities", "courses", "live_sessions",
    "lti", "members", "messaging", "paths", "payments", "playgrounds", "podcasts", "roles", "scorm",
    "sso", "usergroups", "versioning", "scim", "required_training", "company_seats", "newsletter",
    "crm", "crm_salesforce", "peer_review", "xapi",
]

# Plan-gated features that have no plan feature config and no admin toggle:
# the API gates them by key (require_plan(..., feature=...)). In SaaS they are
# resolved too, so the web gates them by what the API allows (a backoffice
# grant included) instead of guessing from the plan name.
GATE_ONLY_FEATURES = [
    key for key in FEATURE_PLAN_REQUIREMENTS if key not in ALL_FEATURES
]

# Keys the web uses for a feature the API knows under another key. Resolved as
# a copy of the API key, so a FeatureGate on the web key follows the gate.
WEB_FEATURE_ALIASES = {
    "api_access": "api_tokens",
    "course_analytics": "analytics_advanced",
}


def _get_plan_from_config(config: dict) -> str:
    """Extract plan from config, supporting both v1 and v2 formats."""
    version = config.get("config_version", "1.0")
    if version.startswith("2"):
        return config.get("plan", "free")
    # v1: plan is under cloud.plan
    return config.get("cloud", {}).get("plan", "free")


def _get_admin_toggle(config: dict, feature: str) -> dict:
    """Get admin toggle for a feature, supporting both v1 and v2 formats."""
    version = config.get("config_version", "1.0")
    if version.startswith("2"):
        return config.get("admin_toggles", {}).get(feature, {})
    # v1: read from features section; map enabled=False → disabled=True
    v1_feature = config.get("features", {}).get(feature, {})
    toggle = {}
    if "enabled" in v1_feature:
        toggle["disabled"] = not v1_feature["enabled"]
    if "copilot_enabled" in v1_feature:
        toggle["copilot_enabled"] = v1_feature["copilot_enabled"]
    if "signup_mode" in v1_feature:
        toggle["signup_mode"] = v1_feature["signup_mode"]
    return toggle


def _get_overrides(config: dict, feature: str) -> dict:
    """Get overrides for a feature from v2 config."""
    version = config.get("config_version", "1.0")
    if not version.startswith("2"):
        return {}
    return config.get("overrides", {}).get(feature, {})


def _fetch_purchased_extras(org_id: int) -> dict:
    """Batch-fetch all purchased-extra values for an org with a single mget."""
    defaults = {"ai": 0, "members": 0, "admin_seats": 0}
    if not org_id:
        return defaults
    try:
        from src.core.redis import get_redis_client
        r = get_redis_client()
        if r is None:
            return defaults
        ai_val = r.get(f"ai_credits_purchased:{org_id}")
        return {
            "ai": int(ai_val) if ai_val else 0,
            "members": 0,
            "admin_seats": 0,
        }
    except Exception:
        return defaults


def _get_purchased_extra(org_id: int, feature: str, _extras: dict | None = None) -> int:
    """Get purchased extra capacity for a feature. Uses pre-fetched extras dict when available."""
    if _extras is not None:
        return _extras.get(feature, 0)
    if not org_id:
        return 0
    try:
        from src.core.redis import get_redis_client
        r = get_redis_client()
        if r is None:
            return 0
        if feature == "ai":
            val = r.get(f"ai_credits_purchased:{org_id}")
            return int(val) if val else 0
    except Exception:
        pass
    return 0


def _state(
    enabled: bool,
    available: bool,
    limit: int,
    required_plan: str | None,
    disabled_by: str | None = None,
    upgrade_plan: str | None = None,
) -> dict:
    return {
        "enabled": enabled,
        "available": available,
        "limit": limit,
        "required_plan": required_plan,
        "disabled_by": disabled_by,
        "upgrade_plan": upgrade_plan,
    }


def _toggle_off_reason(admin_toggle: dict, platform_applies: bool = True) -> str | None:
    """Who turned an available feature off: the org itself, the platform, or nobody."""
    if admin_toggle.get("org_disabled", False):
        return "org"
    if platform_applies and admin_toggle.get("disabled", False):
        return "platform"
    return None


def resolve_feature(feature: str, config: dict, org_id: int = 0, _extras: dict | None = None) -> dict:
    """
    Resolve a single feature's state through all layers.

    Returns:
        {"enabled", "available", "limit", "required_plan", "disabled_by", "upgrade_plan"}

    - "available" = the feature is part of the org's PLAN entitlement (what the
      plan makes usable), independent of any toggle.
    - "enabled" = whether it is actually ON after the toggles.
    - "disabled_by" = why an available feature is off: "org" (the org turned it
      off in its Features settings) or "platform" (backoffice kill switch). None
      when enabled or when it is simply not in the plan.
    - "upgrade_plan" = the cheapest plan that includes the feature when it is not
      available, so the UI can label it with the plan that actually unlocks it.
    - limit=0 means unlimited.

    Two toggles live under admin_toggles[feature]:
    - "org_disabled": the org's own choice. Always honored.
    - "disabled": the backoffice staff member kill switch. It can never take away a feature a
      PAID plan includes; it still governs free orgs and comp-granted extras.
    """
    mode = get_deployment_mode()
    required_plan = FEATURE_PLAN_REQUIREMENTS.get(feature)

    # Always-on features WITH plan limits: enabled in all modes, but limit comes from plan
    if feature in ALWAYS_ON_WITH_LIMITS:
        if mode in ("ee", "oss"):
            return _state(True, True, 0, required_plan)
        # SaaS: always enabled, but respect the plan limit + overrides + packs
        plan = _get_plan_from_config(config)
        plan_config = get_plan_feature_config(plan, feature)
        plan_limit = plan_config.get("limit", 0)
        overrides = _get_overrides(config, feature)
        extra_limit = overrides.get("extra_limit", 0)
        purchased_extra = _get_purchased_extra(org_id, feature, _extras) if org_id else 0
        if plan_limit == 0:
            effective_limit = 0
        else:
            effective_limit = plan_limit + extra_limit + purchased_extra
        return _state(True, True, effective_limit, required_plan)

    admin_toggle = _get_admin_toggle(config, feature)

    # EE mode: everything the license includes is available & unlimited
    # (toggles may still turn it off). EE features left out of the license
    # behave as in OSS mode.
    if mode == "ee":
        if feature in EE_ONLY_FEATURES and not is_ee_feature_licensed(feature):
            return _state(False, False, 0, required_plan, upgrade_plan="enterprise")
        off_by = _toggle_off_reason(admin_toggle)
        return _state(off_by is None, True, 0, required_plan, off_by)

    # OSS mode: EE features unavailable, rest available & unlimited
    if mode == "oss":
        if feature in OSS_BLOCKED_FEATURES:
            return _state(False, False, 0, required_plan, upgrade_plan="enterprise")
        off_by = _toggle_off_reason(admin_toggle)
        return _state(off_by is None, True, 0, required_plan, off_by)

    # SaaS mode: full resolution
    plan = _get_plan_from_config(config)

    # Layer 1: Plan (what the org's plan makes AVAILABLE). plan_includes reads
    # the plan's feature config first, then the plan tier for the features
    # gated by key only (certifications, custom domains, drip...), the same
    # answer the API's plan dependencies give.
    plan_config = get_plan_feature_config(plan, feature)
    plan_enabled = plan_includes(plan, feature)
    plan_limit = plan_config.get("limit", 0)

    # Layer 2: Overrides (a backoffice grant beyond the plan; see grants.py)
    overrides = _get_overrides(config, feature)
    force_enabled = is_granted(config, feature)
    extra_limit = overrides.get("extra_limit", 0)

    # "available" = the org is entitled to this feature: the plan includes it,
    # or staff granted it from the backoffice. This is kept SEPARATE from whether
    # it has been toggled off.
    available = plan_enabled or force_enabled

    # Layer 3: Purchased packs
    purchased_extra = _get_purchased_extra(org_id, feature, _extras) if org_id else 0

    # Layer 4: Effective limit
    if plan_limit == 0:
        effective_limit = 0  # unlimited stays unlimited
    else:
        effective_limit = plan_limit + extra_limit + purchased_extra

    if not available:
        return _state(
            False, False, effective_limit, required_plan,
            upgrade_plan=get_upgrade_plan(plan, feature),
        )

    # Layer 5: Toggles. The backoffice staff member kill switch never takes away a feature
    # the org is PAYING for; the org's own choice always applies.
    plan_guaranteed = plan_enabled and is_paying_plan(plan)
    off_by = _toggle_off_reason(admin_toggle, platform_applies=not plan_guaranteed)

    state = _state(off_by is None, True, effective_limit, required_plan, off_by)
    if force_enabled and not plan_enabled:
        state["granted"] = True
    return state


def resolve_all_features(config: dict, org_id: int = 0) -> dict:
    """Resolve all features for an organization config.

    In SaaS the plan-gated keys without a plan config (GATE_ONLY_FEATURES) and
    the web's aliases are resolved too. Self-hosted modes keep the original
    list: no plan gates them there, and the web has its own mode rules.
    """
    extras = _fetch_purchased_extras(org_id) if org_id else None
    resolved = {
        feature: resolve_feature(feature, config, org_id, extras)
        for feature in ALL_FEATURES
    }
    if get_deployment_mode() == "saas":
        for feature in GATE_ONLY_FEATURES:
            resolved[feature] = resolve_feature(feature, config, org_id, extras)
        for alias, feature in WEB_FEATURE_ALIASES.items():
            resolved[alias] = dict(resolved[feature])
    return resolved
