"""The plan tables match the pricing page, feature by feature.

The public pricing page and the "Pricing & Packaging" Notion page are the
source of truth. PRICING below copies them: the plan where each gated feature
starts, the admin seats, the AI credits and the analytics history. Any change to
plans.py that moves a feature to another plan fails here first, so the pricing
page and the gates can't drift apart again.
"""

import pytest

from src.security.features_utils.plans import (
    AI_CREDIT_LIMITS,
    ANALYTICS_HISTORY_DAYS,
    FEATURE_PLAN_REQUIREMENTS,
    PLAN_FEATURE_CONFIGS,
    PLAN_HIERARCHY,
    PLAN_LIMITS,
    SELF_SERVE_PLANS,
    get_upgrade_plan,
    plan_includes,
)

BUSINESS_LINE = (*SELF_SERVE_PLANS, "enterprise")

# The plan where each gated feature starts on the business line.
PRICING: dict[str, str] = {
    # Every plan (metered by AI credits)
    "ai": "free",
    "messaging": "free",
    # Standard
    "payments": "standard",
    "drip": "standard",
    "communities": "standard",
    "podcasts": "standard",
    "analytics": "standard",
    "collaboration": "standard",
    "contributions": "standard",
    "peer_review": "standard",
    "seo": "standard",
    "usergroups": "standard",
    "newsletter": "standard",
    # Pro
    "affiliates": "pro",
    "paths": "pro",
    "certifications": "pro",
    "playgrounds": "pro",
    "boards": "pro",
    "ai_captions": "pro",
    "custom_domains": "pro",
    "api_tokens": "pro",
    "webhooks": "pro",
    "analytics_advanced": "pro",
    "roles": "pro",
    "versioning": "pro",
    "usergroups_advanced": "pro",
    "crm": "pro",
    # Business
    "company_seats": "business",
    "live_sessions": "business",
    "scheduled_agents": "business",
    "required_training": "business",
    "sso": "business",
    "scim": "business",
    "lti": "business",
    "scorm": "business",
    "xapi": "business",
    "audit_logs": "business",
    # Enterprise
    "crm_salesforce": "enterprise",
}

ADMIN_SEATS = {"standard": 3, "pro": 10, "business": 25, "enterprise": 0}
AI_CREDITS = {"standard": 1000, "pro": 3000, "business": 10000, "enterprise": -1}
HISTORY_YEARS = {"standard": 1, "pro": 1, "business": 3, "enterprise": 7}

# Plan config keys that name the same feature under another key.
CONFIG_KEY = {"api_tokens": "api"}


def _rank(plan: str) -> int:
    return PLAN_HIERARCHY.index(plan)


def test_every_gated_feature_is_on_the_pricing_matrix():
    assert set(FEATURE_PLAN_REQUIREMENTS) == set(PRICING)


@pytest.mark.parametrize("feature,starts_on", sorted(PRICING.items()))
def test_feature_starts_on_its_pricing_plan(feature, starts_on):
    assert FEATURE_PLAN_REQUIREMENTS[feature] == starts_on
    for plan in BUSINESS_LINE:
        assert plan_includes(plan, feature) == (_rank(plan) >= _rank(starts_on)), (feature, plan)


@pytest.mark.parametrize("feature,starts_on", sorted(PRICING.items()))
def test_plan_config_agrees_with_the_requirement(feature, starts_on):
    """A feature with a config entry must be enabled on exactly the plans the
    requirement table says, or the gates and the settings page disagree."""
    key = CONFIG_KEY.get(feature, feature)
    for plan in BUSINESS_LINE:
        features = PLAN_FEATURE_CONFIGS[plan]["features"]
        if key in features:
            assert features[key]["enabled"] == (_rank(plan) >= _rank(starts_on)), (feature, plan)


def test_pro_does_not_include_business_features():
    business_only = [f for f, plan in PRICING.items() if plan == "business"]
    assert business_only
    for feature in business_only:
        assert not plan_includes("pro", feature), feature
        assert get_upgrade_plan("pro", feature) == "business", feature


def test_custom_domain_perk_starts_on_pro():
    for plan in BUSINESS_LINE:
        assert PLAN_FEATURE_CONFIGS[plan]["cloud"]["custom_domain"] == (_rank(plan) >= _rank("pro")), plan


@pytest.mark.parametrize("plan", BUSINESS_LINE)
def test_limits_match_pricing(plan):
    assert PLAN_LIMITS[plan]["admin_seats"] == ADMIN_SEATS[plan]
    assert AI_CREDIT_LIMITS[plan] == AI_CREDITS[plan]
    assert ANALYTICS_HISTORY_DAYS[plan] == HISTORY_YEARS[plan] * 365


def test_retired_personal_plans_keep_what_they_were_sold():
    for plan in ("personal", "personal-family"):
        assert plan_includes(plan, "boards")
        for feature in ("paths", "certifications", "payments", "custom_domains", "company_seats"):
            assert not plan_includes(plan, feature), (plan, feature)


def test_unknown_feature_is_not_a_plan_feature():
    assert not plan_includes("enterprise", "not_a_feature")
