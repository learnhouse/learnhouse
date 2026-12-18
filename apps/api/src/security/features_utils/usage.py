import logging
from datetime import datetime
from src.db.organization_config import OrganizationConfig
from src.services.orgs.org_config_lookup import get_session_org_config
from src.db.billing_usage import UsageEvent
from src.db.user_organizations import UserOrganization
from src.db.courses.courses import Course
from src.db.roles import Role, RoleTypeEnum
from src.db.usergroups import UserGroup
from src.db.podcasts.podcasts import Podcast
from src.db.courses.assignments import Assignment
from sqlalchemy import or_
from src.core.deployment_mode import get_deployment_mode
from src.core.redis import get_redis_client as _get_redis_pool_client
from typing import Literal, Optional, TypeAlias
from fastapi import HTTPException
from sqlmodel import select, func
from sqlmodel.ext.asyncio.session import AsyncSession
from src.security.features_utils.plans import (
    PlanLevel,
    get_plan_limit,
    get_ai_credit_limit,
    plan_meets_requirement,
    get_required_plan_for_feature,
)

logger = logging.getLogger(__name__)

FeatureSet: TypeAlias = Literal[
    "admin_seats",
    "ai",
    "analytics",
    "api",
    "assignments",
    "collaboration",
    "courses",
    "members",
    "payments",
    "podcasts",
    "usergroups",
]

# Features that use plan-based limits (tracked via events in PostgreSQL)
PLAN_BASED_FEATURES = {"courses", "members", "admin_seats"}

# Features that use Redis for usage tracking (non-billing, rate limiting)
REDIS_TRACKED_FEATURES = {"ai", "analytics", "api", "assignments", "collaboration",
                          "payments", "podcasts", "usergroups"}

# Count-limited features whose usage is enforced by counting ACTUAL DB rows
# rather than a mutable Redis counter. Counting rows makes enforcement
# self-healing: the Redis usage counter could drift or be lost (it is an
# ephemeral cache), which silently disabled these limits, e.g. a free org
# could exceed its 5-assignment cap once the counter was gone. usergroups,
# podcasts and assignments are all org-scoped DB entities, so their live count
# is authoritative. (usergroups/podcasts are also disabled on the free plan, so
# they are additionally gated by the enabled check.)
DB_COUNTED_FEATURES = PLAN_BASED_FEATURES | {"usergroups", "podcasts", "assignments"}


def _is_non_saas() -> bool:
    """Check if deployment is in a non-SaaS mode (EE or OSS), which disables plan-based limits."""
    return get_deployment_mode() != 'saas'


def _get_redis_client():
    """Get a Redis client from the shared pool. Raises HTTP 500 if unavailable."""
    r = _get_redis_pool_client()
    if r is None:
        raise HTTPException(
            status_code=500,
            detail="Redis connection string not found",
        )
    return r


_LIMIT_NOUNS = {"members": "members", "admin_seats": "admin seats", "courses": "courses"}


def _limit_detail(feature: str, limit: int) -> str:
    """The 403 for a reached plan limit. Starts with the stable "Usage Limit
    has been reached for X" prefix clients match on, then says what it means:
    nothing is removed, only adding more needs a bigger plan."""
    noun = _LIMIT_NOUNS.get(feature, feature.replace("_", " "))
    return (
        f"Usage Limit has been reached for {feature.capitalize()}. "
        f"Your plan includes {limit} {noun}. Everything you already have stays; "
        f"upgrade to add more."
    )


def _plan_from_config_dict(config: dict) -> PlanLevel:
    """Read the plan out of a raw org config dict (supports v1 and v2 layout)."""
    config = config or {}
    version = str(config.get("config_version", "1.0"))
    if version.startswith("2"):
        return config.get("plan", "free")
    return config.get("cloud", {}).get("plan", "free")


def _get_org_plan(org_config: OrganizationConfig) -> PlanLevel:
    """Get the organization's current plan (supports v1 and v2 config)."""
    return _plan_from_config_dict(org_config.config or {})


# ============================================================================
# Actual Usage Counts (from database)
# ============================================================================

async def _get_actual_member_count(org_id: int, db_session: AsyncSession) -> int:
    """Get actual member count from database."""
    statement = select(func.count()).where(UserOrganization.org_id == org_id)
    return (await db_session.execute(statement)).scalar_one()


async def _get_actual_course_count(org_id: int, db_session: AsyncSession) -> int:
    """Get actual course count from database."""
    statement = select(func.count()).where(Course.org_id == org_id)
    return (await db_session.execute(statement)).scalar_one()


async def _get_actual_admin_seat_count(org_id: int, db_session: AsyncSession) -> int:
    """
    Get count of users with dashboard access (admin seats).
    Admin seat = user with a role that has dashboard.action_access = true
    """
    # Get all roles that could apply: org-specific roles AND global default roles
    statement = select(Role).where(
        or_(
            Role.org_id == org_id,
            Role.role_type == RoleTypeEnum.TYPE_GLOBAL,
        )
    )
    roles = (await db_session.execute(statement)).scalars().all()

    # Find role IDs with dashboard access
    admin_role_ids = []
    for role in roles:
        rights = role.rights
        if isinstance(rights, dict):
            dashboard = rights.get("dashboard", {})
            if dashboard.get("action_access", False):
                admin_role_ids.append(role.id)

    if not admin_role_ids:
        return 0

    # Count users with these roles
    statement = select(func.count()).where(
        UserOrganization.org_id == org_id,
        UserOrganization.role_id.in_(admin_role_ids)
    )
    return (await db_session.execute(statement)).scalar_one()


async def _get_actual_usergroup_count(org_id: int, db_session: AsyncSession) -> int:
    """Get actual usergroup count from the database."""
    statement = select(func.count()).where(UserGroup.org_id == org_id)
    return (await db_session.execute(statement)).scalar_one()


async def _get_actual_podcast_count(org_id: int, db_session: AsyncSession) -> int:
    """Get actual podcast count from the database."""
    statement = select(func.count()).where(Podcast.org_id == org_id)
    return (await db_session.execute(statement)).scalar_one()


async def _get_actual_assignment_count(org_id: int, db_session: AsyncSession) -> int:
    """Get actual assignment count from the database."""
    statement = select(func.count()).where(Assignment.org_id == org_id)
    return (await db_session.execute(statement)).scalar_one()


async def _get_actual_usage(feature: str, org_id: int, db_session: AsyncSession) -> int:
    """Get actual usage count from the database for DB-counted features."""
    if feature == "members":
        return await _get_actual_member_count(org_id, db_session)
    elif feature == "courses":
        return await _get_actual_course_count(org_id, db_session)
    elif feature == "admin_seats":
        return await _get_actual_admin_seat_count(org_id, db_session)
    elif feature == "usergroups":
        return await _get_actual_usergroup_count(org_id, db_session)
    elif feature == "podcasts":
        return await _get_actual_podcast_count(org_id, db_session)
    elif feature == "assignments":
        return await _get_actual_assignment_count(org_id, db_session)
    return 0


# ============================================================================
# Event-Based Usage Tracking (PostgreSQL)
# ============================================================================

def _invalidate_usage_cache(org_id: int) -> None:
    """Invalidate the usage cache for an organization."""
    try:
        r = _get_redis_client()
        r.delete(f"org_usage:{org_id}")
    except Exception:
        pass


async def log_usage_event(
    org_id: int,
    feature: str,
    event_type: Literal["add", "remove"],
    db_session: AsyncSession,
):
    """
    Log a usage event for billing tracking.
    Called when a member/course is added or removed.
    """
    if feature not in PLAN_BASED_FEATURES:
        return

    # UsageEvent is the billing ledger that get_peak_usage and
    # calculate_billable_overage read. The demo generator never calls this, but
    # the demo creates and destroys members and courses on every refresh, so a
    # future caller wiring usage logging into a path the refresh touches would
    # quietly start billing against synthetic churn. Cheaper to make that
    # impossible here than to re-audit every call site later.
    from src.services.demo.guards import is_demo_org

    if await is_demo_org(org_id, db_session):
        return

    # Get current actual count
    usage_after = await _get_actual_usage(feature, org_id, db_session)

    event = UsageEvent(
        org_id=org_id,
        feature=feature,
        event_type=event_type,
        timestamp=datetime.now(),
        usage_after=usage_after,
    )
    db_session.add(event)
    await db_session.commit()

    # Invalidate usage cache
    _invalidate_usage_cache(org_id)


# ============================================================================
# Main Usage Check Functions
# ============================================================================

async def _get_org_config(org_id: int, db_session: AsyncSession) -> Optional[OrganizationConfig]:
    """Return OrganizationConfig with a Redis read-aside cache."""
    from src.services.orgs.cache import get_cached_org_config, set_cached_org_config

    raw = get_cached_org_config(org_id)
    if raw is not None:
        try:
            return OrganizationConfig(**raw)
        except Exception:
            pass

    stmt = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
    org_config = (await db_session.execute(stmt)).scalar_one_or_none()

    if org_config is not None:
        try:
            set_cached_org_config(org_id, org_config.model_dump(mode="json"))
        except Exception:
            pass

    return org_config


async def check_feature_enabled(
    feature: FeatureSet,
    org_id: int,
    db_session: AsyncSession,
) -> bool:
    """
    Check if a feature is enabled for an organization.

    Uses resolve_feature() for v2 configs, falls back to plan-based check for v1.

    Returns:
        True if the feature is enabled

    Raises:
        HTTPException 403 if feature is disabled
    """
    from src.security.features_utils.resolve import resolve_feature

    org_config = await _get_org_config(org_id, db_session)

    if org_config is None:
        raise HTTPException(
            status_code=404,
            detail="Organization has no config",
        )

    resolved = resolve_feature(feature, org_config.config or {}, org_id)

    if not resolved["enabled"]:
        raise HTTPException(
            status_code=403,
            detail=f"{feature.capitalize()} is not enabled for this organization",
        )

    return True


async def check_limits_with_usage(
    feature: FeatureSet,
    org_id: int,
    db_session: AsyncSession,
):
    """Check if usage is within limits for a feature.
    Uses resolve_feature() for unified 4-layer resolution."""
    from src.security.features_utils.resolve import resolve_feature

    org_config = await _get_org_config(org_id, db_session)

    if org_config is None:
        raise HTTPException(
            status_code=404,
            detail="Organization has no config",
        )

    resolved = resolve_feature(feature, org_config.config or {}, org_id)

    # Check if the feature is enabled
    if not resolved["enabled"]:
        raise HTTPException(
            status_code=403,
            detail=f"{feature.capitalize()} is not enabled for this organization",
        )

    # Unlimited (limit=0): no usage check needed
    if resolved["limit"] == 0:
        return True

    org_plan = _get_org_plan(org_config)
    feature_limit = resolved["limit"]

    # DB-counted features: enforce against the live row count so the limit
    # cannot be bypassed by a drifted/lost Redis usage counter.
    if feature in DB_COUNTED_FEATURES:
        current_usage = await _get_actual_usage(feature, org_id, db_session)

        if current_usage >= feature_limit:
            # For non-free plans, allow overage (tracked via events for billing)
            if org_plan not in ("free",):
                return True
            else:
                raise HTTPException(
                    status_code=403,
                    detail=_limit_detail(feature, feature_limit),
                )
        return True

    # Redis-tracked features
    if feature_limit > 0:
        r = _get_redis_client()
        feature_usage = r.get(f"{feature}_usage:{org_id}")

        if feature_usage is None:
            feature_usage_count = 0
        else:
            feature_usage_count = int(feature_usage)

        if feature_limit <= feature_usage_count:
            raise HTTPException(
                status_code=403,
                detail=f"Usage Limit has been reached for {feature.capitalize()}",
            )
    return True


async def check_members_limit_with_pending(
    org_id: int,
    pending_and_new: int,
    db_session: AsyncSession,
):
    """Enforce the members limit counting BOTH joined members and pending/new
    invites.

    ``check_limits_with_usage("members", ...)`` only counts users who have
    already joined, so a free org at (or near) its cap could still queue an
    unbounded number of pending invitations. This folds ``pending_and_new``
    (existing pending invites + the new ones about to be sent) into the count.

    No-op when the members feature is unlimited (limit 0) or the org is on a
    paid plan (paid plans allow tracked overage).
    """
    from src.security.features_utils.resolve import resolve_feature

    org_config = await _get_org_config(org_id, db_session)
    if org_config is None:
        raise HTTPException(status_code=404, detail="Organization has no config")

    resolved = resolve_feature("members", org_config.config or {}, org_id)
    if not resolved["enabled"]:
        raise HTTPException(
            status_code=403,
            detail="Members is not enabled for this organization",
        )

    feature_limit = resolved["limit"]
    if feature_limit == 0:  # unlimited
        return True

    if _get_org_plan(org_config) not in ("free",):
        return True  # paid: allow overage, billing tracks it

    current = await _get_actual_member_count(org_id, db_session)
    if current + max(pending_and_new, 0) > feature_limit:
        raise HTTPException(
            status_code=403,
            detail=_limit_detail("members", feature_limit),
        )
    return True


async def increase_feature_usage(
    feature: FeatureSet,
    org_id: int,
    db_session: AsyncSession,
):
    """Increase usage count for a feature."""
    # Plan-based features - log event
    if feature in PLAN_BASED_FEATURES:
        await log_usage_event(org_id, feature, "add", db_session)
        await _warn_if_near_limit(feature, org_id, db_session)
        return True

    # Redis-tracked features
    r = _get_redis_client()
    feature_usage = r.get(f"{feature}_usage:{org_id}")

    if feature_usage is None:
        feature_usage_count = 0
    else:
        feature_usage_count = int(feature_usage)

    r.set(f"{feature}_usage:{org_id}", feature_usage_count + 1)
    await _warn_if_near_limit(feature, org_id, db_session)
    return True


# Share of a count limit at which the org's admins get a heads-up.
NEAR_LIMIT_RATIO = 0.8


async def _warn_if_near_limit(feature: str, org_id: int, db_session: AsyncSession) -> None:
    """Notify the org's admins once a day while a count-limited feature sits at
    or above 80% of its plan limit. Never raises."""
    if feature not in DB_COUNTED_FEATURES or _is_non_saas():
        return
    try:
        from src.security.features_utils.resolve import resolve_feature

        org_config = await _get_org_config(org_id, db_session)
        if org_config is None:
            return
        resolved = resolve_feature(feature, org_config.config or {}, org_id)
        limit = resolved["limit"]
        if not resolved["enabled"] or not limit or limit < 0:
            return
        used = await _get_actual_usage(feature, org_id, db_session)
        if used < limit * NEAR_LIMIT_RATIO:
            return
        from src.services.feature_notifications import notify_plan_limit_near

        await notify_plan_limit_near(db_session, org_id, feature, used, limit)
    except Exception:
        logger.warning("Plan limit check failed for %s in org %s", feature, org_id, exc_info=True)


async def decrease_feature_usage(
    feature: FeatureSet,
    org_id: int,
    db_session: AsyncSession,
):
    """Decrease usage count for a feature."""
    # Plan-based features - log event
    if feature in PLAN_BASED_FEATURES:
        await log_usage_event(org_id, feature, "remove", db_session)
        return True

    # Redis-tracked features
    r = _get_redis_client()
    feature_usage = r.get(f"{feature}_usage:{org_id}")

    if feature_usage is None:
        feature_usage_count = 0
    else:
        feature_usage_count = int(feature_usage)

    r.set(f"{feature}_usage:{org_id}", max(0, feature_usage_count - 1))
    return True


# ============================================================================
# Feature Access Check (Plan-Based Features)
# ============================================================================

async def check_feature_access(
    feature: str,
    org_id: int,
    db_session: AsyncSession,
) -> bool:
    """
    Check if a feature is accessible based on plan level or OSS mode.

    For features that require a minimum plan level (e.g., versioning requires 'standard'),
    this function checks:
    1. If OSS mode is enabled → allow access
    2. If the organization's plan meets the required level → allow access
    3. Otherwise → deny access with 403

    Args:
        feature: The feature key (e.g., 'versioning', 'ai')
        org_id: The organization ID
        db_session: Database session

    Returns:
        True if access is allowed

    Raises:
        HTTPException 403 if access is denied
    """
    # OSS mode enables all features
    if _is_non_saas():
        return True

    # Get required plan for this feature
    required_plan = get_required_plan_for_feature(feature)

    # If no plan requirement, allow access
    if required_plan is None:
        return True

    org_config = await _get_org_config(org_id, db_session)

    if org_config is None:
        raise HTTPException(
            status_code=404,
            detail="Organization has no config",
        )

    org_plan = _get_org_plan(org_config)

    # Check if plan meets requirement (or staff granted the feature)
    from src.security.features_utils.grants import is_granted

    if not plan_meets_requirement(org_plan, required_plan) and not is_granted(org_config.config, feature):
        raise HTTPException(
            status_code=403,
            detail=f"{feature.capitalize()} requires {required_plan} plan or higher. Current plan: {org_plan}",
        )

    return True


# ============================================================================
# Billing Calculation Functions (from events)
# ============================================================================

async def get_usage_at_timestamp(
    org_id: int,
    feature: str,
    timestamp: datetime,
    db_session: AsyncSession,
) -> int:
    """Get usage count at a specific point in time."""
    statement = (
        select(UsageEvent)
        .where(
            UsageEvent.org_id == org_id,
            UsageEvent.feature == feature,
            UsageEvent.timestamp <= timestamp,
        )
        .order_by(UsageEvent.timestamp.desc())
        .limit(1)
    )
    event = (await db_session.execute(statement)).scalars().first()
    return event.usage_after if event else 0


async def get_peak_usage(
    org_id: int,
    feature: str,
    start_date: datetime,
    end_date: datetime,
    db_session: AsyncSession,
) -> int:
    """Get peak (maximum) usage during a date range."""
    statement = (
        select(func.max(UsageEvent.usage_after))
        .where(
            UsageEvent.org_id == org_id,
            UsageEvent.feature == feature,
            UsageEvent.timestamp >= start_date,
            UsageEvent.timestamp <= end_date,
        )
    )
    peak = (await db_session.execute(statement)).scalars().first()

    if peak is None:
        # No events in range - get usage at start of range
        return await get_usage_at_timestamp(org_id, feature, start_date, db_session)

    return peak


async def get_usage_events(
    org_id: int,
    feature: str,
    start_date: datetime,
    end_date: datetime,
    db_session: AsyncSession,
) -> list[UsageEvent]:
    """Get all usage events in a date range."""
    statement = (
        select(UsageEvent)
        .where(
            UsageEvent.org_id == org_id,
            UsageEvent.feature == feature,
            UsageEvent.timestamp >= start_date,
            UsageEvent.timestamp <= end_date,
        )
        .order_by(UsageEvent.timestamp)
    )
    return list((await db_session.execute(statement)).scalars().all())


async def calculate_weighted_average_usage(
    org_id: int,
    feature: str,
    start_date: datetime,
    end_date: datetime,
    db_session: AsyncSession,
) -> float:
    """
    Calculate time-weighted average usage over a period.
    This is the fairest billing method for mid-period starts.
    """
    events = await get_usage_events(org_id, feature, start_date, end_date, db_session)

    # Get initial usage at start of period
    initial_usage = await get_usage_at_timestamp(org_id, feature, start_date, db_session)

    if not events:
        # No changes during period - usage was constant
        return float(initial_usage)

    total_seconds = (end_date - start_date).total_seconds()
    if total_seconds <= 0:
        return float(initial_usage)

    weighted_sum = 0.0
    current_usage = initial_usage
    current_time = start_date

    for event in events:
        # Add weighted contribution for time at current usage level
        duration = (event.timestamp - current_time).total_seconds()
        weighted_sum += current_usage * duration

        # Update to new usage level
        current_usage = event.usage_after
        current_time = event.timestamp

    # Add final segment from last event to end of period
    duration = (end_date - current_time).total_seconds()
    weighted_sum += current_usage * duration

    return weighted_sum / total_seconds


async def calculate_billable_overage(
    org_id: int,
    feature: str,
    start_date: datetime,
    end_date: datetime,
    plan_limit: int,
    db_session: AsyncSession,
    method: Literal["peak", "average"] = "peak",
) -> dict:
    """
    Calculate billable overage for a period.

    Args:
        org_id: Organization ID
        feature: Feature name (members, courses)
        start_date: Billing period start
        end_date: Billing period end
        plan_limit: Plan limit for the feature (0 = unlimited)
        method: "peak" for max usage, "average" for weighted average

    Returns:
        Dict with usage details and overage
    """
    if plan_limit == 0:  # Unlimited
        return {
            "feature": feature,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "limit": "unlimited",
            "usage": 0,
            "overage": 0,
            "method": method,
        }

    if method == "peak":
        usage = await get_peak_usage(org_id, feature, start_date, end_date, db_session)
    else:
        usage = await calculate_weighted_average_usage(
            org_id, feature, start_date, end_date, db_session
        )

    overage = max(0, usage - plan_limit) if plan_limit > 0 else 0

    return {
        "feature": feature,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "limit": plan_limit,
        "usage": round(usage, 2) if isinstance(usage, float) else usage,
        "overage": round(overage, 2) if isinstance(overage, float) else overage,
        "method": method,
    }


async def get_billing_summary(
    org_id: int,
    start_date: datetime,
    end_date: datetime,
    db_session: AsyncSession,
    method: Literal["peak", "average"] = "peak",
) -> dict:
    """
    Get complete billing summary for an organization for a period.
    """
    statement = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
    org_config = (await db_session.execute(statement)).scalars().first()

    if org_config is None:
        return {"error": "Organization has no config"}

    org_plan = _get_org_plan(org_config)

    summary = {
        "org_id": org_id,
        "plan": org_plan,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "method": method,
        "features": {},
    }

    for feature in PLAN_BASED_FEATURES:
        plan_limit = get_plan_limit(org_plan, feature)
        feature_billing = await calculate_billable_overage(
            org_id, feature, start_date, end_date, plan_limit, db_session, method
        )
        summary["features"][feature] = feature_billing

    return summary


async def get_all_orgs_with_overage(
    start_date: datetime,
    end_date: datetime,
    db_session: AsyncSession,
    method: Literal["peak", "average"] = "peak",
) -> list[dict]:
    """
    Get all organizations with overage for batch billing.
    """
    # Get all orgs that have events in this period
    statement = (
        select(UsageEvent.org_id)
        .where(
            UsageEvent.timestamp >= start_date,
            UsageEvent.timestamp <= end_date,
        )
        .distinct()
    )
    org_ids = (await db_session.execute(statement)).scalars().all()

    results = []
    for org_id in org_ids:
        summary = await get_billing_summary(org_id, start_date, end_date, db_session, method)

        # Check if any feature has overage
        has_overage = any(
            f.get("overage", 0) > 0
            for f in summary.get("features", {}).values()
        )

        if has_overage:
            results.append(summary)

    return results


# ============================================================================
# Admin Seat Management
# ============================================================================

async def _seat_cap_exempt(org_id: int, db_session: AsyncSession) -> bool:
    """The shared demo org joins every visitor as an admin: never capped."""
    from src.services.demo.guards import is_demo_org

    return await is_demo_org(org_id, db_session)


async def check_admin_seat_limit(
    org_id: int,
    db_session: AsyncSession,
) -> bool:
    """
    Check if the organization can add another admin seat.
    Call this before assigning a role with dashboard access.

    Returns:
        True if allowed

    Raises:
        HTTPException 403 if the plan's admin-seat limit is already reached.

    NOTE: ``admin_seats`` is NOT a resolvable feature; it has no plan
    ``enabled`` flag of its own (it is derived from ``members.admin_limit``).
    Routing it through ``check_limits_with_usage``/``resolve_feature`` therefore
    resolved it as "disabled" for EVERY SaaS org and 403'd every admin promotion
    with "Admin_seats is not enabled". Resolve the limit directly from the plan
    (``get_plan_limit``) and enforce against the live seat count instead.
    """
    if _is_non_saas():
        return True

    org_config = await _get_org_config(org_id, db_session)
    if org_config is None:
        # Degrade open on a misconfigured org rather than blocking role changes.
        return True

    org_plan = _get_org_plan(org_config)
    # Every plan caps admin seats (pricing: Standard 3, Pro 10, Business 25,
    # Enterprise unlimited), the same cap invitations already apply
    # (invitations.policy.capacity). Admins already over it keep their seat;
    # only a new one is refused.
    limit = get_plan_limit(org_plan, "admin_seats")
    if limit <= 0:
        return True  # 0 == unlimited
    if await _seat_cap_exempt(org_id, db_session):
        return True

    current = await _get_actual_admin_seat_count(org_id, db_session)
    if current >= limit:
        raise HTTPException(
            status_code=403,
            detail=_limit_detail("admin_seats", limit),
        )
    return True


def _role_grants_dashboard_access(role: Optional[Role]) -> bool:
    """True if a role occupies an admin seat (dashboard.action_access == true).

    Mirrors the seat-counting logic in ``_get_actual_admin_seat_count`` so the
    gate and the count agree on what an "admin seat" is. Tolerates ``rights``
    being either a plain dict or a Pydantic model.
    """
    if role is None:
        return False
    rights = role.rights
    if rights is None:
        return False
    if not isinstance(rights, dict):
        try:
            rights = rights.model_dump()
        except Exception:
            return False
    return bool(rights.get("dashboard", {}).get("action_access", False))


async def enforce_admin_seat_limit_for_role_rights_change(
    org_id: int,
    role_id: int,
    will_grant_dashboard: bool,
    currently_grants_dashboard: bool,
    db_session: AsyncSession,
) -> None:
    """Enforce the admin-seat cap when a role's ``dashboard.action_access`` is
    turned ON (false -> true).

    Because seats are derived from role rights, flipping a role that N members
    already hold instantly converts all N into admin seats, a bulk grant that
    the per-assignment gate cannot see. This validates the projected seat total
    (current seats + the holders about to be converted) against the plan limit.
    No-op for non-SaaS, unlimited seats, the demo org, or a role held by nobody.
    """
    if _is_non_saas():
        return
    if not will_grant_dashboard or currently_grants_dashboard:
        return  # not a false->true transition: no new seats created

    holders = (await db_session.execute(
        select(func.count()).where(
            UserOrganization.org_id == org_id,
            UserOrganization.role_id == role_id,
        )
    )).scalar_one()
    if holders == 0:
        return  # nobody holds this role yet; assignment is gated separately

    org_config = await _get_org_config(org_id, db_session)
    if org_config is None:
        return
    org_plan = _get_org_plan(org_config)
    limit = get_plan_limit(org_plan, "admin_seats")
    if limit <= 0:
        return  # unlimited
    if await _seat_cap_exempt(org_id, db_session):
        return

    # Holders of a non-dashboard role are not currently counted as seats, so the
    # projected total is the current seat count plus everyone about to convert.
    current = await _get_actual_admin_seat_count(org_id, db_session)
    if current + holders > limit:
        raise HTTPException(
            status_code=403,
            detail=_limit_detail("admin_seats", limit),
        )


async def enforce_admin_seat_limit_for_role_change(
    org_id: int,
    user_id: int,
    new_role: Optional[Role],
    db_session: AsyncSession,
) -> None:
    """Enforce the admin-seat limit when ``user_id`` is being assigned
    ``new_role`` in ``org_id``.

    Only a NET-NEW seat is checked:
    - Granting a non-dashboard role (a demotion, or a normal-member role) never
      raises; you can always remove admins or add regular members.
    - Moving a user who already occupies an admin seat between two
      dashboard-access roles consumes no new seat, so it is not blocked.
    - Granting a dashboard-access role to a user who does not already hold one
      (a promotion, or a brand-new admin membership) is gated by
      ``check_admin_seat_limit`` and raises 403 for an org at its limit.
    """
    if not _role_grants_dashboard_access(new_role):
        return

    # If the org has no config we cannot resolve its plan/limit; don't block a
    # role change on that misconfiguration (enforcement degrades open, matching
    # the non-SaaS skip inside check_limits_with_usage).
    if await _get_org_config(org_id, db_session) is None:
        return

    # Does the user already occupy an admin seat in this org? If so, swapping
    # admin roles adds no seat.
    current = (await db_session.execute(
        select(UserOrganization).where(
            UserOrganization.org_id == org_id,
            UserOrganization.user_id == user_id,
        )
    )).scalars().first()
    if current is not None and current.role_id is not None:
        current_role = (await db_session.execute(
            select(Role).where(Role.id == current.role_id)
        )).scalars().first()
        if _role_grants_dashboard_access(current_role):
            return

    await check_admin_seat_limit(org_id, db_session)


async def get_admin_seat_usage(
    org_id: int,
    db_session: AsyncSession,
) -> dict:
    """Get admin seat usage summary."""
    statement = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
    org_config = (await db_session.execute(statement)).scalars().first()

    if org_config is None:
        return {"error": "Organization has no config"}

    org_plan = _get_org_plan(org_config)
    current_usage = await _get_actual_admin_seat_count(org_id, db_session)
    limit = get_plan_limit(org_plan, "admin_seats")

    return {
        "plan": org_plan,
        "current_usage": current_usage,
        "limit": limit if limit > 0 else "unlimited",
        "remaining": (limit - current_usage) if limit > 0 else "unlimited",
    }


def is_role_dashboard_enabled(role: Role) -> bool:
    """Check if a role has dashboard access."""
    rights = role.rights
    if isinstance(rights, dict):
        dashboard = rights.get("dashboard", {})
        return dashboard.get("action_access", False)
    return False


# ============================================================================
# AI Credit Management Functions (Redis)
# ============================================================================

async def _base_ai_credits(org_id: int, org_plan: str, db_session: AsyncSession) -> int:
    """The plan's AI credit allowance, capped while the org is on a free trial."""
    base = get_ai_credit_limit(org_plan)
    if base == 0:
        return base
    from src.services.plans.trial import trial_ai_credit_cap

    cap = await trial_ai_credit_cap(db_session, org_id, org_plan)
    if cap is None:
        return base
    return cap if base == -1 else min(base, cap)


async def check_ai_credits(
    org_id: int,
    db_session: AsyncSession,
) -> bool:
    """Check if the organization has AI credits available."""
    from src.security.features_utils.resolve import resolve_feature

    statement = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
    org_config = (await db_session.execute(statement)).scalars().first()

    if org_config is None:
        raise HTTPException(
            status_code=404,
            detail="Organization has no config",
        )

    resolved = resolve_feature("ai", org_config.config or {}, org_id)

    if not resolved["enabled"]:
        raise HTTPException(
            status_code=403,
            detail="AI is not enabled for this organization",
        )

    if _is_non_saas():
        return True

    org_plan = _get_org_plan(org_config)
    r = _get_redis_client()

    base_credits = await _base_ai_credits(org_id, org_plan, db_session)

    if base_credits == -1:
        return True

    if base_credits == 0:
        raise HTTPException(
            status_code=403,
            detail="AI credits are not available on the free plan. Please upgrade to Standard or Pro.",
        )

    # Include override extra_limit
    config = org_config.config or {}
    extra = 0
    if config.get("config_version", "1.0").startswith("2"):
        extra = config.get("overrides", {}).get("ai", {}).get("extra_limit", 0)

    # Batch-fetch both keys in a single round-trip
    purchased_raw, used_raw = r.mget(
        f"ai_credits_purchased:{org_id}",
        f"ai_credits_used:{org_id}",
    )
    purchased_credits_count = int(purchased_raw) if purchased_raw else 0

    total_credits = base_credits + extra + purchased_credits_count

    used_credits_count = int(used_raw) if used_raw else 0

    remaining_credits = total_credits - used_credits_count
    if remaining_credits <= 0:
        raise HTTPException(
            status_code=403,
            detail=f"AI credit limit reached. You have used all {total_credits} credits.",
        )

    return True


def deduct_ai_credit(
    org_id: int,
    db_session: AsyncSession,
    amount: int = 1,
) -> int:
    """Deduct AI credits from the organization.

    Kept for backwards compatibility with call sites that still invoke the
    legacy check+deduct pattern. New code must use :func:`reserve_ai_credit`
    which bundles the check and deduction into a single Redis round-trip so
    that concurrent requests cannot race past the configured limit.
    """
    r = _get_redis_client()
    return r.incrby(f"ai_credits_used:{org_id}", amount)


# Lua script lives at module level so redis-py can cache the SHA.
# KEYS[1] = ai_credits_used:<org>
# KEYS[2] = ai_credits_purchased:<org>
# ARGV[1] = base credits, ARGV[2] = extra credits, ARGV[3] = amount,
# ARGV[4] = "1" if unlimited plan (base == -1) else "0".
# Returns new used-count on success, -1 when over quota.
_ATOMIC_RESERVE_LUA = """
local unlimited = ARGV[4]
local amount = tonumber(ARGV[3])
if unlimited == "1" then
    return redis.call("INCRBY", KEYS[1], amount)
end
local base = tonumber(ARGV[1])
local extra = tonumber(ARGV[2])
local purchased = tonumber(redis.call("GET", KEYS[2]) or "0")
local used = tonumber(redis.call("GET", KEYS[1]) or "0")
local total = base + extra + purchased
if total - used < amount then
    return -1
end
return redis.call("INCRBY", KEYS[1], amount)
"""


# The demo org is one shared organization whose credit pool every visitor
# draws from; without a per-visitor ceiling one visitor can drain it for all.
DEMO_AI_DAILY_REQUESTS_PER_USER = 20
_DEMO_AI_DAILY_KEY = "ai_demo_daily:{org_id}:{user_id}:{day}"
_DEMO_AI_DAILY_TTL_SECONDS = 2 * 24 * 3600


async def _enforce_demo_visitor_ai_cap(org_id: int, db_session: AsyncSession) -> None:
    """Cap each demo visitor at ``DEMO_AI_DAILY_REQUESTS_PER_USER`` AI requests/day.

    The acting user comes from ``enforce_ai_rate_limit``, which every AI route
    calls first. Calls without one (background jobs) fall through to the org
    pool. Raises 429 using the shared rate-limit envelope.
    """
    from datetime import timezone

    from src.services.demo.guards import is_demo_org
    from src.services.security.rate_limiting import ai_acting_user

    acting = ai_acting_user.get()
    if not acting or acting[1] != int(org_id):
        return
    if not await is_demo_org(org_id, db_session):
        return

    user_id = acting[0]
    r = _get_redis_client()
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    key = _DEMO_AI_DAILY_KEY.format(org_id=org_id, user_id=user_id, day=day)
    try:
        count = int(r.incr(key))
        if count == 1:
            r.expire(key, _DEMO_AI_DAILY_TTL_SECONDS)
    except Exception:
        # Fail closed, like the credit reservation itself.
        raise HTTPException(
            status_code=503,
            detail="AI credit store temporarily unavailable. Please retry.",
        )
    if count > DEMO_AI_DAILY_REQUESTS_PER_USER:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": (
                    f"The demo allows {DEMO_AI_DAILY_REQUESTS_PER_USER} AI requests "
                    "per visitor per day. Try again tomorrow."
                ),
            },
        )


async def _load_org_config_for_ai(org_id: int, db_session: AsyncSession):
    # Every metered AI call reads this row three times (the feature gate, the
    # reservation, the settlement limits), and Atlas again before each model
    # step: reuse the row the request already loaded instead of a SELECT each.
    from src.services.orgs.org_config_lookup import get_session_org_config

    return await get_session_org_config(db_session, org_id)


async def reserve_ai_credit(
    org_id: int,
    db_session: AsyncSession,
    amount: int = 1,
) -> int:
    """
    Atomically verify that the organization has ``amount`` AI credits available
    and decrement the used-counter in a single Redis round-trip. Raises
    ``HTTPException(403)`` matching the historical error shape of
    :func:`check_ai_credits` when the quota would be exceeded, so callers can
    drop the helper in without altering their response contract.

    Returns the new ``ai_credits_used`` count.
    """
    from src.security.features_utils.resolve import resolve_feature

    org_config = await _load_org_config_for_ai(org_id, db_session)
    if org_config is None:
        raise HTTPException(status_code=404, detail="Organization has no config")

    resolved = resolve_feature("ai", org_config.config or {}, org_id)
    if not resolved["enabled"]:
        raise HTTPException(
            status_code=403,
            detail="AI is not enabled for this organization",
        )

    await _enforce_demo_visitor_ai_cap(org_id, db_session)

    # Non-SaaS deployments do not enforce limits but still track usage.
    if _is_non_saas():
        r = _get_redis_client()
        return int(r.incrby(f"ai_credits_used:{org_id}", amount))

    org_plan = _get_org_plan(org_config)
    base_credits = await _base_ai_credits(org_id, org_plan, db_session)

    config = org_config.config or {}
    extra = 0
    if config.get("config_version", "1.0").startswith("2"):
        extra = config.get("overrides", {}).get("ai", {}).get("extra_limit", 0) or 0

    r = _get_redis_client()

    if base_credits == 0:
        # The plan grants no base credits, but the org may still have *purchased*
        # AI credit packs (or been granted an override extra_limit). Only reject
        # when there is genuinely no available capacity, otherwise a paying
        # customer would be denied access to credits they already bought.
        purchased = int(r.get(f"ai_credits_purchased:{org_id}") or 0)
        if extra + purchased <= 0:
            raise HTTPException(
                status_code=403,
                detail="AI credits are not available on the free plan. Please upgrade to Standard or Pro.",
            )

    unlimited = "1" if base_credits == -1 else "0"

    try:
        reserve = r.register_script(_ATOMIC_RESERVE_LUA)
        new_used = reserve(
            keys=[
                f"ai_credits_used:{org_id}",
                f"ai_credits_purchased:{org_id}",
            ],
            args=[
                str(max(0, base_credits)),
                str(int(extra)),
                str(int(amount)),
                unlimited,
            ],
        )
    except Exception:
        # Fail closed: prefer quota denial over silent over-use.
        raise HTTPException(
            status_code=503,
            detail="AI credit store temporarily unavailable. Please retry.",
        )

    if int(new_used) == -1:
        purchased = int(r.get(f"ai_credits_purchased:{org_id}") or 0)
        total = (0 if base_credits == -1 else base_credits) + extra + purchased
        raise HTTPException(
            status_code=403,
            detail=f"AI credit limit reached. You have used all {total} credits.",
        )

    if unlimited == "0":
        await _warn_if_ai_credits_low(r, org_id, db_session, base_credits, extra, int(new_used), int(amount))
    return int(new_used)


# Share of the org's credits left at which its admins get a heads-up.
AI_CREDITS_LOW_RATIO = 0.1


async def _warn_if_ai_credits_low(
    r, org_id: int, db_session: AsyncSession, base: int, extra: int, used: int, amount: int
) -> None:
    """Notify the org's admins when this reservation took the balance below 10%
    of its credits (deduped per day). Never raises."""
    try:
        purchased = int(r.get(f"ai_credits_purchased:{org_id}") or 0)
        total = max(0, int(base)) + int(extra) + purchased
        remaining = total - used
        threshold = total * AI_CREDITS_LOW_RATIO
        if total <= 0 or not (remaining < threshold <= remaining + amount):
            return
        from src.services.feature_notifications import notify_ai_credits_low

        await notify_ai_credits_low(db_session, org_id, remaining, total)
    except Exception:
        logger.warning("AI credit low check failed for org %s", org_id, exc_info=True)


_REFUND_LUA = """
local current = tonumber(redis.call("GET", KEYS[1]) or "0")
local decrement = tonumber(ARGV[1])
local new_val = current - decrement
if new_val < 0 then new_val = 0 end
redis.call("SET", KEYS[1], new_val)
return new_val
"""


# Charge up to ARGV[3] credits, never past the org's total: the settlement of a
# metered request whose real cost exceeded its reservation. Returns the amount
# actually charged. ARGV like _ATOMIC_RESERVE_LUA.
_CHARGE_UP_TO_LUA = """
local amount = tonumber(ARGV[3])
if ARGV[4] == "1" then
    redis.call("INCRBY", KEYS[1], amount)
    return amount
end
local total = tonumber(ARGV[1]) + tonumber(ARGV[2]) + tonumber(redis.call("GET", KEYS[2]) or "0")
local used = tonumber(redis.call("GET", KEYS[1]) or "0")
local room = total - used
if room <= 0 then return 0 end
if room < amount then amount = room end
redis.call("INCRBY", KEYS[1], amount)
return amount
"""


async def ai_credit_limits(org_id: int, db_session: AsyncSession) -> dict:
    """The org's credit limits as the reservation sees them (for settlement)."""
    org_config = await _load_org_config_for_ai(org_id, db_session)
    if org_config is None:
        return {"base": 0, "extra": 0, "unlimited": True}
    if _is_non_saas():
        return {"base": 0, "extra": 0, "unlimited": True}
    base = await _base_ai_credits(org_id, _get_org_plan(org_config), db_session)
    config = org_config.config or {}
    extra = 0
    if config.get("config_version", "1.0").startswith("2"):
        extra = config.get("overrides", {}).get("ai", {}).get("extra_limit", 0) or 0
    return {"base": max(0, base), "extra": int(extra), "unlimited": base == -1}


def charge_ai_credit_up_to(org_id: int, amount: int, limits: Optional[dict] = None) -> int:
    """Charge up to ``amount`` more credits without going past the org's total.

    Used when a metered request settles above its reservation; returns what was
    actually charged (less than ``amount`` when the org ran out mid-request).
    Without ``limits`` (see :func:`ai_credit_limits`) nothing is capped.
    """
    if amount <= 0:
        return 0
    limits = limits or {"base": 0, "extra": 0, "unlimited": True}
    r = _get_redis_client()
    script = r.register_script(_CHARGE_UP_TO_LUA)
    return int(
        script(
            keys=[f"ai_credits_used:{org_id}", f"ai_credits_purchased:{org_id}"],
            args=[
                str(int(limits.get("base", 0))),
                str(int(limits.get("extra", 0))),
                str(int(amount)),
                "1" if limits.get("unlimited") else "0",
            ],
        )
    )


def refund_ai_credit(org_id: int, amount: int = 1) -> int:
    """
    Refund ``amount`` previously-reserved AI credits. Callers that use
    :func:`reserve_ai_credit` before dispatching to the model should refund on
    downstream failure so a transient AI outage does not consume the org's
    quota. The decrement is clamped at zero so accidental double-refunds do
    not mint free credits.
    """
    if amount <= 0:
        return 0
    r = _get_redis_client()
    script = r.register_script(_REFUND_LUA)
    return int(script(keys=[f"ai_credits_used:{org_id}"], args=[str(int(amount))]))


def add_ai_credits(org_id: int, amount: int) -> int:
    """Add purchased AI credits to the organization."""
    r = _get_redis_client()
    return r.incrby(f"ai_credits_purchased:{org_id}", amount)


def set_ai_credits(org_id: int, amount: int) -> int:
    """Set purchased AI credits to an absolute value (backoffice-only operation)."""
    r = _get_redis_client()
    r.set(f"ai_credits_purchased:{org_id}", amount)
    return amount


def reset_ai_credits_usage(org_id: int) -> bool:
    """Reset AI credit usage for the organization (for new billing period)."""
    r = _get_redis_client()
    r.set(f"ai_credits_used:{org_id}", 0)
    return True


async def get_ai_credits_summary(org_id: int, db_session: AsyncSession) -> dict:
    """Get a summary of AI credits for an organization.

    Uses a single Redis connection and pipelines the key fetches to minimize
    round-trips (purchased + used credits fetched in one call).
    """
    org_config = await get_session_org_config(db_session, org_id)

    if org_config is None:
        return {"error": "Organization has no config"}

    org_plan = _get_org_plan(org_config)

    r = _get_redis_client()

    if _is_non_saas():
        used_credits = r.get(f"ai_credits_used:{org_id}")
        used_credits_count = int(used_credits) if used_credits else 0
        return {
            "plan": org_plan,
            "mode": get_deployment_mode(),
            "base_credits": "unlimited",
            "purchased_credits": 0,
            "total_credits": "unlimited",
            "used_credits": used_credits_count,
            "remaining_credits": "unlimited",
        }

    base_credits = await _base_ai_credits(org_id, org_plan, db_session)

    config = org_config.config or {}
    extra = 0
    if config.get("config_version", "1.0").startswith("2"):
        extra = config.get("overrides", {}).get("ai", {}).get("extra_limit", 0) or 0

    # Batch-fetch both keys in a single round-trip
    purchased_raw, used_raw = r.mget(
        f"ai_credits_purchased:{org_id}",
        f"ai_credits_used:{org_id}",
    )
    purchased_credits_count = int(purchased_raw) if purchased_raw else 0
    used_credits_count = int(used_raw) if used_raw else 0

    if base_credits == -1:
        return {
            "plan": org_plan,
            "base_credits": "unlimited",
            "purchased_credits": purchased_credits_count,
            "total_credits": "unlimited",
            "used_credits": used_credits_count,
            "remaining_credits": "unlimited",
        }

    total_credits = base_credits + extra + purchased_credits_count
    remaining_credits = max(0, total_credits - used_credits_count)

    return {
        "plan": org_plan,
        "base_credits": base_credits,
        "purchased_credits": purchased_credits_count,
        "total_credits": total_credits,
        "used_credits": used_credits_count,
        "remaining_credits": remaining_credits,
    }
