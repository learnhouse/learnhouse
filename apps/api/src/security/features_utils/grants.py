"""
Feature grants: a single feature given to one organization on top of its plan.

Platform staff grant them from the backoffice (a deal that includes one feature
of a higher plan, a pilot, a partner). A grant lives in the org config, next to
the plan:

    config["overrides"][<feature>] = {
        "force_enabled": True,
        "granted_at": "2026-12-18T10:00:00+00:00",
        "granted_by": "Jane Doe",
        "note": "Pilot until the contract is signed",
        "expires_at": "2027-03-01T00:00:00+00:00",   # optional
    }

Every plan gate reads it through ``is_granted``: the resolver behind
``resolved_features`` (what the web shows), the router plan dependencies (what
the API allows) and the plan-change cleanup (what a downgrade turns off). A plan
change never touches ``overrides``, so a grant outlives upgrades and
downgrades until staff revoke it or it expires.

A few features have more than one key (API access is ``api`` in the resolver
and the admin toggles, ``api_tokens`` on the API gate). ``GRANT_ALIASES`` maps
them to the one key a grant is stored under, so granting API access unlocks
both.
"""

from datetime import datetime, timezone
from typing import Any


# Features staff can grant, in the order the backoffice lists them. Each key is
# the one the grant is stored under; plan_includes() decides whether the plan
# already has it. Always-on features (courses, assignments, folders, messaging,
# AI) are left out: every plan has them.
GRANTABLE_FEATURES: tuple[str, ...] = (
    # Standard
    "analytics", "collaboration", "contributions", "communities", "peer_review", "drip",
    "payments", "podcasts", "seo", "usergroups", "newsletter",
    # Pro
    "api", "webhooks", "affiliates", "boards", "certifications", "paths", "custom_domains",
    "playgrounds", "roles", "versioning", "analytics_advanced", "usergroups_advanced", "crm",
    "ai_captions",
    # Business
    "live_sessions", "audit_logs", "scorm", "sso", "lti", "xapi", "scim", "required_training",
    "company_seats", "scheduled_agents",
    # Enterprise
    "crm_salesforce",
)

# Other keys a feature goes by -> the key its grant is stored under.
GRANT_ALIASES: dict[str, str] = {
    "api_tokens": "api",
    "api_access": "api",
    "course_analytics": "analytics_advanced",
}


def grant_key(feature: str) -> str:
    """The key a grant for ``feature`` is stored under."""
    return GRANT_ALIASES.get(feature, feature)


def keys_for_grant(feature: str) -> tuple[str, ...]:
    """Every key a grant stored under ``feature`` unlocks (itself and its aliases)."""
    key = grant_key(feature)
    return (key, *sorted(alias for alias, target in GRANT_ALIASES.items() if target == key))


def is_grantable(feature: str) -> bool:
    return grant_key(feature) in GRANTABLE_FEATURES


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _overrides(config: Any) -> dict:
    if not isinstance(config, dict):
        return {}
    if not str(config.get("config_version", "1.0")).startswith("2"):
        return {}
    overrides = config.get("overrides")
    return overrides if isinstance(overrides, dict) else {}


def get_grant(config: Any, feature: str, now: datetime | None = None) -> dict | None:
    """The live grant for ``feature``, or None.

    Only an explicit ``force_enabled: True`` counts (a malformed value never
    unlocks anything), and a grant past its ``expires_at`` is over. An
    unreadable ``expires_at`` is treated as expired: the grant is off rather
    than permanent by mistake.
    """
    overrides = _overrides(config)
    for key in dict.fromkeys((grant_key(feature), feature)):
        entry = overrides.get(key)
        if not isinstance(entry, dict) or entry.get("force_enabled") is not True:
            continue
        expires = entry.get("expires_at")
        if expires not in (None, ""):
            until = _parse_time(expires)
            if until is None or until <= (now or datetime.now(timezone.utc)):
                continue
        return entry
    return None


def is_granted(config: Any, feature: str, now: datetime | None = None) -> bool:
    """Whether staff granted ``feature`` to the org and the grant is still live."""
    return get_grant(config, feature, now) is not None


def grant_expired(config: Any, feature: str, now: datetime | None = None) -> bool:
    """A grant was made for ``feature`` but its end date has passed."""
    entry = _overrides(config).get(grant_key(feature))
    if not isinstance(entry, dict) or entry.get("force_enabled") is not True:
        return False
    return get_grant(config, feature, now) is None


def saas_grant(config: Any, feature: str) -> bool:
    """A live grant, counted only in SaaS (self-hosted modes have no plans to
    grant beyond). For the gates that keep their own mode rules."""
    from src.core.deployment_mode import get_deployment_mode

    return get_deployment_mode() == "saas" and is_granted(config, feature)
