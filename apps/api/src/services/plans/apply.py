"""Write an organization's SaaS plan: the one place billing changes a plan.

Used by the internal plan endpoint (Stripe billing) and by EE billing integrations.
"""

from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, Request, status
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.services.orgs.cache import invalidate_org_cache, invalidate_org_config_cache
from src.services.orgs.orgs import update_org_with_config_no_auth
from src.services.orgs.usage import invalidate_usage_cache

# Valid SaaS plan names (mirrors src/security/features_utils/plans.py)
VALID_PLANS = {
    "free",
    "personal",
    "personal-family",
    "standard",
    "pro",
    "business",
    "enterprise",
}


@dataclass
class AppliedPlan:
    org_id: int
    plan: str
    trial_converted: bool
    org_created: Optional[str]


async def apply_org_plan(
    request: Request, db_session: AsyncSession, org_id: int, plan: str
) -> AppliedPlan:
    if plan not in VALID_PLANS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid plan '{plan}'. Valid plans: {sorted(VALID_PLANS)}",
        )

    org = (
        await db_session.execute(select(Organization).where(Organization.id == org_id))
    ).scalars().first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    # The demo's plan is owned by its bundle config and is rewritten on every
    # refresh, so a write here would be silently undone within the hour. More
    # importantly, this is what billing calls after a successful payment; a
    # plan write landing on the demo means somebody was charged for it.
    if org.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The demo organization's plan cannot be changed.",
        )

    # Plain values: the plan-change reactions below commit (and may roll back),
    # which would expire the loaded row.
    org_slug, org_created = org.slug, org.creation_date

    org_config = (
        await db_session.execute(
            select(OrganizationConfig).where(OrganizationConfig.org_id == org.id)
        )
    ).scalars().first()
    if org_config is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization config not found",
        )

    # Preserve the existing config and only set the plan. Support both v1
    # (cloud.plan) and v2 (plan) config layouts, mirroring
    # features_utils.resolve._get_plan_from_config.
    config = dict(org_config.config or {})
    version = str(config.get("config_version", "1.0"))
    if version.startswith("2"):
        config["plan"] = plan
    else:
        cloud = dict(config.get("cloud", {}))
        cloud["plan"] = plan
        config["cloud"] = cloud

    # Persist via the existing org config service (no reimplementation). It
    # also runs the plan-change reactions (trial settled, Free plan content
    # rules on a downgrade, their undo on an upgrade).
    await update_org_with_config_no_auth(request, config, org_id, db_session)

    # Billing calls this after a payment. Buying the plan the trial already
    # runs on doesn't change the plan string, so settle the trial explicitly:
    # a paying org must never be moved to Free when the date passes.
    from src.services.plans.trial import mark_converted

    trial_converted = await mark_converted(db_session, org_id, plan)

    # A plan change must be reflected immediately. Proactively invalidate every
    # cache that would otherwise serve the OLD plan/limits until its TTL lapses:
    #   - org config + org-by-slug caches (the badge / plan reads),
    #   - the usage cache (the limit denominators), which the generic config
    #     update path never invalidates, so without this a freshly-upgraded org
    #     shows its new plan badge but stale free-tier limits (e.g. Pro plan with
    #     "Courses 2/1" and "Limit reached") for up to the cache TTL.
    invalidate_org_config_cache(org_id)
    invalidate_org_cache(org_slug)
    invalidate_usage_cache(org_id)

    return AppliedPlan(
        org_id=org_id, plan=plan, trial_converted=trial_converted, org_created=org_created
    )
