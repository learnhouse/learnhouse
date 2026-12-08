"""
Plan-based feature restriction utilities.

Single source of truth for plan hierarchy, feature configs, and limits.
Org config only stores the plan name (cloud.plan); all feature settings
are derived from these definitions at runtime.
"""

from typing import Literal


# Plan type definition - matches OrgCloudConfig
PlanLevel = Literal["free", "personal", "personal-family", "standard", "pro", "business", "enterprise"]

# Plan hierarchy (lower index = lower tier)
PLAN_HIERARCHY: list[str] = ["free", "personal", "personal-family", "standard", "pro", "business", "enterprise"]

# Feature to required plan mapping
FEATURE_PLAN_REQUIREMENTS: dict[str, PlanLevel] = {
    # AI is available from the free plan (metered by a starter credit allowance);
    # access is gated by remaining AI credits rather than by plan tier.
    "ai": "free",
    "analytics": "standard",
    "collaboration": "standard",
    # Course contributions: learners suggest edits and give feedback from the
    # learner page, authors review them. Same tier as live collaboration.
    "contributions": "standard",
    "communities": "standard",
    "peer_review": "standard",
    "drip": "standard",
    "payments": "standard",
    "podcasts": "standard",
    "live_sessions": "business",
    "seo": "standard",
    "usergroups": "standard",
    "api_tokens": "pro",
    "webhooks": "pro",
    # The affiliate program sits under payments (Standard) in the dashboard
    # but is a Pro feature on the pricing page.
    "affiliates": "pro",
    # Boards are in Pro and up on the business line. The retired Personal
    # plans also had them: their configs below say so, and plan_includes()
    # reads the config before this table.
    "boards": "pro",
    "certifications": "pro",
    "paths": "pro",
    "messaging": "free",
    "custom_domains": "pro",
    "playgrounds": "pro",
    "roles": "pro",
    "versioning": "pro",
    "analytics_advanced": "pro",
    "audit_logs": "business",
    "scorm": "business",
    "sso": "business",
    "lti": "business",
    "xapi": "business",
    "scim": "business",
    "required_training": "business",
    "company_seats": "business",
    # Newsletters and one-off emails to learners (EE). The plan limit is the
    # monthly number of newsletter emails the org may send (0 = unlimited).
    "newsletter": "standard",
    # User groups beyond the basics (smart rules, nesting, group managers, the
    # group space, messaging and manager digests). Basic groups stay on the
    # "usergroups" gate above.
    "usergroups_advanced": "pro",
    # CRM integrations (EE): HubSpot on Pro, Salesforce on Enterprise (the
    # convention for Salesforce connectors, and its API needs an edition
    # most small teams don't run).
    "crm": "pro",
    "crm_salesforce": "enterprise",
    # AI that is plan-gated on top of the credits that meter it (pricing page:
    # AI captions are Pro and up, scheduled Atlas agents Business and up).
    "ai_captions": "pro",
    "scheduled_agents": "business",
}

# Atlas (chat, the AI editor, course translation) is on every plan; AI credits
# meter it. Only scheduled Atlas agents need a plan (Business).
ATLAS_REQUIRED_PLAN: PlanLevel = "free"

# The plans an organization can buy today, cheapest first. Free and the
# Personal plans are retired: orgs already on them keep them, nobody new gets
# them. Pricing source of truth: the public pricing page and the canonical
# "Pricing & Packaging" Notion page; tests/security/test_plan_matrix.py pins
# every gate below to that page.
SELF_SERVE_PLANS: tuple[str, ...] = ("standard", "pro", "business")

# How far back analytics go, by plan (pricing page: 1, 1, 3 and 7 years).
ANALYTICS_HISTORY_DAYS: dict[str, int] = {
    "free": 365,
    "personal": 365,
    "personal-family": 365,
    "standard": 365,
    "pro": 365,
    "business": 1095,
    "enterprise": 2555,
}

# ============================================================================
# Comprehensive plan feature configs (single source of truth)
# ============================================================================
# Each plan defines: features (enabled + limits), general settings, cloud flags.
# limit=0 means unlimited for that feature.

PLAN_FEATURE_CONFIGS: dict[str, dict] = {
    "free": {
        "features": {
            # AI is enabled on free with a starter credit allowance (see
            # AI_CREDIT_LIMITS). Usage is metered by credits, not blocked by plan.
            "ai": {"enabled": True, "limit": 0},
            "analytics": {"enabled": False, "limit": 0},
            "api": {"enabled": False, "limit": 0},
            "assignments": {"enabled": True, "limit": 5},
            "collaboration": {"enabled": False, "limit": 0},
            "courses": {"enabled": True, "limit": 1},

            "members": {"admin_limit": 1, "enabled": True, "limit": 10},
            "payments": {"enabled": False},

            "usergroups": {"enabled": False, "limit": 0},
            "podcasts": {"enabled": False, "limit": 0},
            "live_sessions": {"enabled": False, "limit": 0},
            "boards": {"enabled": False, "limit": 0},
            "folders": {"enabled": True},
            "paths": {"enabled": False},
            "messaging": {"enabled": True},
            "communities": {"enabled": False},
            "peer_review": {"enabled": False},
            "playgrounds": {"enabled": False, "limit": 0},
            "roles": {"enabled": False},
            "scorm": {"enabled": False},
            "sso": {"enabled": False},
            "lti": {"enabled": False},
            "xapi": {"enabled": False},
            "scim": {"enabled": False},
            "versioning": {"enabled": False},
            "webhooks": {"enabled": False, "limit": 0},
            "audit_logs": {"enabled": False},
            "required_training": {"enabled": False},
            "company_seats": {"enabled": False},
            "newsletter": {"enabled": False, "limit": 0},
            "crm": {"enabled": False},
            "crm_salesforce": {"enabled": False},
        },
        "general": {"watermark": True},
        "cloud": {"plan": "free", "custom_domain": False},
    },
    "personal": {
        "features": {
            "ai": {"enabled": True, "limit": 1000},
            "analytics": {"enabled": False, "limit": 0},
            "api": {"enabled": False, "limit": 0},
            "assignments": {"enabled": True, "limit": 0},
            "collaboration": {"enabled": False, "limit": 0},
            "courses": {"enabled": True, "limit": 0},

            "members": {"admin_limit": 1, "enabled": True, "limit": 4},
            "payments": {"enabled": False},

            "usergroups": {"enabled": False, "limit": 0},
            "podcasts": {"enabled": False, "limit": 0},
            "live_sessions": {"enabled": False, "limit": 0},
            "boards": {"enabled": True, "limit": 0},
            "folders": {"enabled": True},
            "paths": {"enabled": False},
            "messaging": {"enabled": True},
            "communities": {"enabled": False},
            "peer_review": {"enabled": False},
            "playgrounds": {"enabled": False, "limit": 0},
            "roles": {"enabled": False},
            "scorm": {"enabled": False},
            "sso": {"enabled": False},
            "lti": {"enabled": False},
            "xapi": {"enabled": False},
            "scim": {"enabled": False},
            "versioning": {"enabled": False},
            "webhooks": {"enabled": False, "limit": 0},
            "audit_logs": {"enabled": False},
            "required_training": {"enabled": False},
            "company_seats": {"enabled": False},
            "newsletter": {"enabled": False, "limit": 0},
            "crm": {"enabled": False},
            "crm_salesforce": {"enabled": False},
        },
        "general": {"watermark": False},
        "cloud": {"plan": "personal", "custom_domain": False},
    },
    "personal-family": {
        "features": {
            "ai": {"enabled": True, "limit": 3000},
            "analytics": {"enabled": False, "limit": 0},
            "api": {"enabled": False, "limit": 0},
            "assignments": {"enabled": True, "limit": 0},
            "collaboration": {"enabled": False, "limit": 0},
            "courses": {"enabled": True, "limit": 0},

            "members": {"admin_limit": 4, "enabled": True, "limit": 4},
            "payments": {"enabled": False},

            "usergroups": {"enabled": False, "limit": 0},
            "podcasts": {"enabled": False, "limit": 0},
            "live_sessions": {"enabled": False, "limit": 0},
            "boards": {"enabled": True, "limit": 0},
            "folders": {"enabled": True},
            "paths": {"enabled": False},
            "messaging": {"enabled": True},
            "communities": {"enabled": False},
            "peer_review": {"enabled": False},
            "playgrounds": {"enabled": False, "limit": 0},
            "roles": {"enabled": False},
            "scorm": {"enabled": False},
            "sso": {"enabled": False},
            "lti": {"enabled": False},
            "xapi": {"enabled": False},
            "scim": {"enabled": False},
            "versioning": {"enabled": False},
            "webhooks": {"enabled": False, "limit": 0},
            "audit_logs": {"enabled": False},
            "required_training": {"enabled": False},
            "company_seats": {"enabled": False},
            "newsletter": {"enabled": False, "limit": 0},
            "crm": {"enabled": False},
            "crm_salesforce": {"enabled": False},
        },
        "general": {"watermark": False},
        "cloud": {"plan": "personal-family", "custom_domain": False},
    },
    "standard": {
        "features": {
            "ai": {"enabled": True, "limit": 1000},
            "analytics": {"enabled": True, "limit": 0},
            "api": {"enabled": False, "limit": 0},
            "assignments": {"enabled": True, "limit": 0},
            "collaboration": {"enabled": True, "limit": 0},
            "courses": {"enabled": True, "limit": 0},

            "members": {"admin_limit": 3, "enabled": True, "limit": 0},
            "payments": {"enabled": True},

            "usergroups": {"enabled": True, "limit": 0},
            "podcasts": {"enabled": True, "limit": 0},
            "live_sessions": {"enabled": False, "limit": 0},
            "boards": {"enabled": False, "limit": 0},
            "folders": {"enabled": True},
            "paths": {"enabled": False},
            "messaging": {"enabled": True},
            "communities": {"enabled": True},
            "peer_review": {"enabled": True},
            "playgrounds": {"enabled": False, "limit": 0},
            "roles": {"enabled": False},
            "scorm": {"enabled": False},
            "sso": {"enabled": False},
            "lti": {"enabled": False},
            "xapi": {"enabled": False},
            "scim": {"enabled": False},
            "versioning": {"enabled": False},
            "webhooks": {"enabled": False, "limit": 0},
            "audit_logs": {"enabled": False},
            "required_training": {"enabled": False},
            "company_seats": {"enabled": False},
            "newsletter": {"enabled": True, "limit": 10000},
            "crm": {"enabled": False},
            "crm_salesforce": {"enabled": False},
        },
        "general": {"watermark": False},
        "cloud": {"plan": "standard", "custom_domain": False},
    },
    "pro": {
        "features": {
            "ai": {"enabled": True, "limit": 3000},
            "analytics": {"enabled": True, "limit": 0},
            "api": {"enabled": True, "limit": 0},
            "assignments": {"enabled": True, "limit": 0},
            "collaboration": {"enabled": True, "limit": 0},
            "courses": {"enabled": True, "limit": 0},

            "members": {"admin_limit": 10, "enabled": True, "limit": 0},
            "payments": {"enabled": True},

            "usergroups": {"enabled": True, "limit": 0},
            "podcasts": {"enabled": True, "limit": 0},
            "live_sessions": {"enabled": False, "limit": 0},
            "boards": {"enabled": True, "limit": 0},
            "folders": {"enabled": True},
            "paths": {"enabled": True},
            "messaging": {"enabled": True},
            "communities": {"enabled": True},
            "peer_review": {"enabled": True},
            "playgrounds": {"enabled": True, "limit": 0},
            "roles": {"enabled": True},
            "scorm": {"enabled": False},
            "sso": {"enabled": False},
            "lti": {"enabled": False},
            "xapi": {"enabled": False},
            "scim": {"enabled": False},
            "versioning": {"enabled": True},
            "webhooks": {"enabled": True, "limit": 0},
            "audit_logs": {"enabled": False},
            "required_training": {"enabled": False},
            "company_seats": {"enabled": False},
            "newsletter": {"enabled": True, "limit": 50000},
            "crm": {"enabled": True},
            "crm_salesforce": {"enabled": False},
        },
        "general": {"watermark": False},
        "cloud": {"plan": "pro", "custom_domain": True},
    },
    "business": {
        "features": {
            "ai": {"enabled": True, "limit": 10000},
            "analytics": {"enabled": True, "limit": 0},
            "api": {"enabled": True, "limit": 0},
            "assignments": {"enabled": True, "limit": 0},
            "collaboration": {"enabled": True, "limit": 0},
            "courses": {"enabled": True, "limit": 0},

            "members": {"admin_limit": 25, "enabled": True, "limit": 0},
            "payments": {"enabled": True},

            "usergroups": {"enabled": True, "limit": 0},
            "podcasts": {"enabled": True, "limit": 0},
            "live_sessions": {"enabled": True, "limit": 0},
            "boards": {"enabled": True, "limit": 0},
            "folders": {"enabled": True},
            "paths": {"enabled": True},
            "messaging": {"enabled": True},
            "communities": {"enabled": True},
            "peer_review": {"enabled": True},
            "playgrounds": {"enabled": True, "limit": 0},
            "roles": {"enabled": True},
            "scorm": {"enabled": True},
            "sso": {"enabled": True},
            "lti": {"enabled": True},
            "xapi": {"enabled": True},
            "scim": {"enabled": True},
            "versioning": {"enabled": True},
            "webhooks": {"enabled": True, "limit": 0},
            "audit_logs": {"enabled": True},
            "required_training": {"enabled": True},
            "company_seats": {"enabled": True},
            "newsletter": {"enabled": True, "limit": 100000},
            "crm": {"enabled": True},
            "crm_salesforce": {"enabled": False},
        },
        "general": {"watermark": False},
        "cloud": {"plan": "business", "custom_domain": True},
    },
    "enterprise": {
        "features": {
            "ai": {"enabled": True, "limit": 10000},
            "analytics": {"enabled": True, "limit": 0},
            "api": {"enabled": True, "limit": 0},
            "assignments": {"enabled": True, "limit": 0},
            "collaboration": {"enabled": True, "limit": 0},
            "courses": {"enabled": True, "limit": 0},

            "members": {"admin_limit": 0, "enabled": True, "limit": 0},
            "payments": {"enabled": True},

            "usergroups": {"enabled": True, "limit": 0},
            "podcasts": {"enabled": True, "limit": 0},
            "live_sessions": {"enabled": True, "limit": 0},
            "boards": {"enabled": True, "limit": 0},
            "folders": {"enabled": True},
            "paths": {"enabled": True},
            "messaging": {"enabled": True},
            "communities": {"enabled": True},
            "peer_review": {"enabled": True},
            "playgrounds": {"enabled": True, "limit": 0},
            "roles": {"enabled": True},
            "scorm": {"enabled": True},
            "sso": {"enabled": True},
            "lti": {"enabled": True},
            "xapi": {"enabled": True},
            "scim": {"enabled": True},
            "versioning": {"enabled": True},
            "webhooks": {"enabled": True, "limit": 0},
            "audit_logs": {"enabled": True},
            "required_training": {"enabled": True},
            "company_seats": {"enabled": True},
            "newsletter": {"enabled": True, "limit": 250000},
            "crm": {"enabled": True},
            "crm_salesforce": {"enabled": True},
        },
        "general": {"watermark": False},
        "cloud": {"plan": "enterprise", "custom_domain": True},
    },
}

# Plan-based resource limits (for plan-based features checked against DB counts)
# 0 = unlimited
PLAN_LIMITS: dict[str, dict[str, int]] = {
    plan: {
        "courses": cfg["features"]["courses"]["limit"],
        "members": cfg["features"]["members"]["limit"],
        "admin_seats": cfg["features"]["members"]["admin_limit"],
    }
    for plan, cfg in PLAN_FEATURE_CONFIGS.items()
}

# AI credit allocation per plan
# 0 = no access, -1 = unlimited
# Free orgs get a starter allowance of AI credits so new teachers can try the AI
# features (incl. AI podcast/audio generation) before upgrading. When these run
# out, the AI endpoints return 402/403 which the UI surfaces as an upgrade prompt.
AI_CREDIT_LIMITS: dict[str, int] = {
    "free": 20,
    "personal": 500,
    "personal-family": 3000,
    "standard": 1000,
    "pro": 3000,
    "business": 10000,
    "enterprise": -1,
}


# ============================================================================
# Lookup helpers
# ============================================================================

def get_plan_feature_config(plan: str, feature: str) -> dict:
    """
    Get the full feature config for a plan.

    Returns:
        Dict with at least {enabled, limit} keys. Returns disabled/0 for unknown features.
    """
    cfg = PLAN_FEATURE_CONFIGS.get(plan, PLAN_FEATURE_CONFIGS["free"])
    return cfg["features"].get(feature, {"enabled": False, "limit": 0})


def is_paying_plan(plan: str) -> bool:
    """
    Whether `plan` is a paid plan (anything above free).

    Features INCLUDED in a paid plan are guaranteed to the organization: the
    backoffice kill switch can never disable them. It still governs free orgs and
    comp-granted extras. The org's own toggle is separate and always applies.
    See resolve_feature().
    """
    return plan not in ("free",)


# Plans an organization can move up to, in order. The personal line is a
# separate product for individual creators, so organizations on the business
# line (free/standard/pro/business) are never pointed at it.
_BUSINESS_UPGRADES: list[str] = ["standard", "pro", "business", "enterprise"]


def plan_includes(plan: str, feature: str) -> bool:
    """Whether `plan` includes `feature`, by the plan tables alone (no
    deployment mode, no org overrides; see resolve_feature for those).

    The plan's feature config answers first, so a plan off the business line
    (the retired Personal plans have boards but not Standard's features) is
    read as it was sold. Gates without a feature config (certifications,
    custom domains, drip...) follow FEATURE_PLAN_REQUIREMENTS up the business
    line. A feature in neither table is not a plan feature: False.
    """
    features = PLAN_FEATURE_CONFIGS.get(plan, PLAN_FEATURE_CONFIGS["free"])["features"]
    if feature in features:
        return bool(features[feature].get("enabled", False))
    required = FEATURE_PLAN_REQUIREMENTS.get(feature)
    if required is None:
        return False
    if plan in ("personal", "personal-family") and required not in ("free", "personal", "personal-family"):
        return False
    current = PLAN_HIERARCHY.index(plan) if plan in PLAN_HIERARCHY else 0
    return current >= PLAN_HIERARCHY.index(required)


def get_upgrade_plan(plan: str, feature: str) -> str | None:
    """
    Cheapest plan above `plan` that includes `feature`.

    Used to label a locked feature with the plan that actually unlocks it, which
    can differ from FEATURE_PLAN_REQUIREMENTS (e.g. boards are in Personal but not
    in Standard, so a Personal org moving to the business line needs Pro).
    Returns None when the feature is already included or no plan includes it.
    """
    if plan_includes(plan, feature):
        return None
    for candidate in get_upgrade_candidates(plan):
        if plan_includes(candidate, feature):
            return candidate
    return None


def get_upgrade_candidates(plan: str) -> list[str]:
    """Plans above `plan` it can move up to, cheapest first (see _BUSINESS_UPGRADES)."""
    if plan in ("personal", "personal-family"):
        return PLAN_HIERARCHY[PLAN_HIERARCHY.index(plan) + 1:]
    current = PLAN_HIERARCHY.index(plan) if plan in PLAN_HIERARCHY else 0
    return [p for p in _BUSINESS_UPGRADES if PLAN_HIERARCHY.index(p) > current]


def is_feature_enabled_for_plan(plan: str, feature: str) -> bool:
    """Check if a feature is enabled for a given plan."""
    from src.core.deployment_mode import EE_ONLY_FEATURES, get_deployment_mode, is_ee_feature_licensed
    mode = get_deployment_mode()
    if mode == 'ee':
        return feature not in EE_ONLY_FEATURES or is_ee_feature_licensed(feature)
    if mode == 'oss':
        # OSS enables all non-EE features
        return feature not in ('analytics', 'api', 'sso', 'audit_logs', 'scorm', 'lti', 'xapi', 'scim', 'required_training', 'company_seats', 'newsletter', 'crm', 'crm_salesforce')
    return get_plan_feature_config(plan, feature).get("enabled", False)


def get_feature_limit_for_plan(plan: str, feature: str) -> int:
    """
    Get the limit for a specific feature from the plan config.

    Returns:
        The limit (0 = unlimited).
    """
    from src.core.deployment_mode import get_deployment_mode
    mode = get_deployment_mode()
    if mode != 'saas':
        return 0  # Unlimited in EE and OSS modes
    return get_plan_feature_config(plan, feature).get("limit", 0)


def get_plan_config(plan: str) -> dict:
    """Get the full plan config. Returns free config for unknown plans."""
    return PLAN_FEATURE_CONFIGS.get(plan, PLAN_FEATURE_CONFIGS["free"])


def get_ai_credit_limit(plan: str) -> int:
    """
    Get the AI credit limit for a specific plan.

    Returns:
        The AI credit limit (0 = no access, -1 = unlimited)
    """
    from src.core.deployment_mode import get_deployment_mode
    mode = get_deployment_mode()
    if mode != 'saas':
        return -1  # Unlimited in EE and OSS modes
    return AI_CREDIT_LIMITS.get(plan, 0)


def get_plan_limit(plan: str, feature: str) -> int:
    """
    Get the limit for a plan-based feature (courses, members, admin_seats).

    Returns:
        The limit for the feature (0 means unlimited)
    """
    from src.core.deployment_mode import get_deployment_mode
    mode = get_deployment_mode()
    if mode != 'saas':
        return 0  # Unlimited in EE and OSS modes
    plan_limits = PLAN_LIMITS.get(plan, PLAN_LIMITS["free"])
    return plan_limits.get(feature, 0)


def plan_meets_requirement(current_plan: str, required_plan: str) -> bool:
    """
    Check if the current plan meets or exceeds the required plan level.
    """
    from src.core.deployment_mode import get_deployment_mode
    mode = get_deployment_mode()
    if mode == 'ee':
        return True
    if mode == 'oss':
        # Business and Enterprise gate EE-only features (SSO, LTI, SCORM,
        # audit logs), which the community edition doesn't ship.
        return required_plan not in ('business', 'enterprise')
    # SaaS: normal hierarchy check
    try:
        current_index = PLAN_HIERARCHY.index(current_plan)
    except ValueError:
        current_index = 0
    try:
        required_index = PLAN_HIERARCHY.index(required_plan)
    except ValueError:
        required_index = 0
    return current_index >= required_index


def get_required_plan_for_feature(feature_key: str) -> PlanLevel | None:
    """
    Get the required plan level for a specific feature.
    """
    return FEATURE_PLAN_REQUIREMENTS.get(feature_key)
