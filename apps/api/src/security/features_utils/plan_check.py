"""
FastAPI dependencies for plan-based feature restrictions.

Provides dependency functions to enforce plan requirements at the router level.
"""

import logging

from fastapi import Depends, HTTPException, Request
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.deployment_mode import get_deployment_mode, EE_ONLY_FEATURES, OSS_BLOCKED_FEATURES, is_ee_feature_licensed
from src.core.events.database import get_db_session
from src.db.communities.communities import Community
from src.security.features_utils.plans import (
    FEATURE_PLAN_REQUIREMENTS,
    PlanLevel,
    get_upgrade_plan,
    plan_includes,
    plan_meets_requirement,
)

logger = logging.getLogger(__name__)


def _check_mode_bypass(feature_name: str, feature: str | None = None) -> bool | None:
    """
    Check mode-based bypass for plan dependencies.

    Returns:
        True if access should be granted without plan check
        None if normal plan check should proceed (SaaS mode)

    Raises:
        HTTPException 403 if access is blocked (OSS + EE-only feature)
    """
    mode = get_deployment_mode()
    if mode == 'ee':
        feature_key = feature or feature_name.lower().replace(' ', '_')
        if feature_key in EE_ONLY_FEATURES and not is_ee_feature_licensed(feature_key):
            raise HTTPException(
                status_code=403,
                detail=f"{feature_name} is not included in your LearnHouse license.",
            )
        return True
    if mode == 'oss':
        feature_key = feature or feature_name.lower().replace(' ', '_')
        if feature_key in OSS_BLOCKED_FEATURES:
            raise HTTPException(
                status_code=403,
                detail=f"{feature_name} is not available in OSS mode. Enterprise Edition is required.",
            )
        return True
    return None  # SaaS: proceed with plan check


def _client_org_id(request: Request) -> int | None:
    """org_id from the path, else the query string (both client-supplied)."""
    for raw in (
        request.path_params.get("org_id"),
        request.query_params.get("org_id"),
    ):
        if raw is not None:
            try:
                return int(raw)
            except (ValueError, TypeError):
                pass
    return None


def _reconcile_org_id(client_org_id: int | None, resource_org_id: int | None) -> int | None:
    """The resource's own org wins; a mismatching client org_id is rejected
    so a paid org's id can't unlock another org's resource."""
    if resource_org_id is None:
        return client_org_id
    if client_org_id is not None and client_org_id != resource_org_id:
        raise HTTPException(
            status_code=403,
            detail="org_id does not match the requested resource",
        )
    return resource_org_id


async def get_org_plan(org_id: int, db_session: AsyncSession) -> PlanLevel:
    """
    Query the organization's current plan from OrganizationConfig.

    Args:
        org_id: The organization ID
        db_session: Database session

    Returns:
        The organization's plan level

    An org without an OrganizationConfig row is treated as "free" (the
    lowest plan, so nothing paid unlocks) rather than 404ing every page that
    checks a plan.
    """
    from src.services.orgs.org_config_lookup import get_session_org_config

    # The MFA and auth-method gates already loaded this row for the request.
    org_config = await get_session_org_config(db_session, org_id)

    if org_config is None:
        logger.warning("Organization %s has no configuration; treating its plan as free", org_id)
        return "free"

    # Support both v1 (cloud.plan) and v2 (plan) config formats
    config = org_config.config or {}
    version = config.get("config_version", "1.0")
    if version.startswith("2"):
        return config.get("plan", "free")
    return config.get("cloud", {}).get("plan", "free")


async def _entitled(
    org_id: int,
    current_plan: str,
    required_plan: str | None,
    db_session: AsyncSession,
    feature: str | None = None,
) -> bool:
    """Whether the org may use a plan-gated feature.

    With a ``feature`` key the plan tables decide (``plan_includes``: the same
    source the pricing page, the resolver and the web read), plus a grant on
    top of the plan from the backoffice (see grants.py; expired grants and
    malformed values never count),
    which resolve_feature also honours, so the API and the UI never disagree.
    Without one, the older plan-hierarchy check on ``required_plan`` applies.
    """
    if feature is None:
        return plan_meets_requirement(current_plan, required_plan or "free")
    if plan_includes(current_plan, feature):
        return True
    from src.security.features_utils.grants import is_granted
    from src.services.orgs.org_config_lookup import get_session_org_config

    org_config = await get_session_org_config(db_session, org_id)
    return is_granted(getattr(org_config, "config", None), feature)


async def org_grant(org_id: int, feature: str, db_session: AsyncSession) -> bool:
    """Whether staff granted ``feature`` to the org (SaaS only, see grants.py)."""
    from src.security.features_utils.grants import saas_grant
    from src.services.orgs.org_config_lookup import get_session_org_config

    org_config = await get_session_org_config(db_session, org_id)
    return saas_grant(getattr(org_config, "config", None), feature)


async def plan_or_grant(org_id: int, required_plan: str, feature: str, db_session: AsyncSession) -> bool:
    """The older plan-tier check (``plan_meets_requirement``, with its own
    EE/OSS answers) or a backoffice grant of ``feature``. For gates written
    against a plan name rather than a feature key."""
    if plan_meets_requirement(await get_org_plan(org_id, db_session), required_plan):
        return True
    return await org_grant(org_id, feature, db_session)


def _plan_to_buy(required_plan: str, current_plan: str, feature: str | None = None) -> str:
    """The plan an upgrade message should name: the cheapest plan above the
    org's that includes the feature. Personal plans are a separate line for
    individual creators that organizations can't buy into, so an org on the
    business line is pointed at the cheapest business plan instead."""
    from src.security.features_utils.plans import PLAN_HIERARCHY

    if feature is not None:
        return get_upgrade_plan(current_plan, feature) or FEATURE_PLAN_REQUIREMENTS.get(feature) or required_plan
    if required_plan in ("personal", "personal-family") and current_plan not in ("personal", "personal-family"):
        below_standard = PLAN_HIERARCHY.index(current_plan) < PLAN_HIERARCHY.index("standard") if current_plan in PLAN_HIERARCHY else True
        return "standard" if below_standard else required_plan
    return required_plan


def plan_error(feature_name: str, required_plan: str | None, current_plan: str, feature: str | None = None) -> HTTPException:
    """The 403 every plan gate raises. The wording is read by the web
    (upgrade prompts parse the plan name), keep it stable."""
    plan = _plan_to_buy(required_plan or FEATURE_PLAN_REQUIREMENTS.get(feature or "", "standard"), current_plan, feature)
    return HTTPException(
        status_code=403,
        detail=f"{feature_name} requires a {plan.capitalize()} plan or higher. "
        f"Your organization is currently on the {current_plan.capitalize()} plan.",
    )


async def enforce_org_plan(
    org_id: int,
    required_plan: str | None,
    feature_name: str,
    db_session: AsyncSession,
    feature: str | None = None,
) -> bool:
    """Raise the plan 403 unless the org is entitled (SaaS only; callers
    handle the mode bypass first)."""
    current_plan = await get_org_plan(org_id, db_session)
    if not await _entitled(org_id, current_plan, required_plan, db_session, feature):
        raise plan_error(feature_name, required_plan, current_plan, feature)
    return True


async def check_org_plan(
    org_id: int,
    required_plan: PlanLevel | None,
    feature_name: str,
    db_session: AsyncSession,
    feature: str | None = None,
) -> bool:
    """Service-level equivalent of the router plan dependencies, for routes
    whose target org only appears in the request body. Pass ``feature`` (a
    FEATURE_PLAN_REQUIREMENTS key) so the plan tables decide."""
    bypass = _check_mode_bypass(feature_name, feature)
    if bypass is not None:
        return bypass
    return await enforce_org_plan(org_id, required_plan, feature_name, db_session, feature)


async def check_org_feature_plan(org_id: int, feature: str, feature_name: str, db_session: AsyncSession) -> bool:
    """``check_org_plan`` by feature key alone."""
    return await check_org_plan(org_id, FEATURE_PLAN_REQUIREMENTS.get(feature), feature_name, db_session, feature=feature)


def require_plan(required_plan: PlanLevel | None, feature_name: str, feature: str | None = None):
    """
    Factory function that returns a FastAPI dependency to enforce plan requirements.

    Usage in router:
        dependencies=[Depends(require_feature_plan("api_tokens", "API Access"))]

    Args:
        required_plan: The minimum plan level required (fallback when no feature key)
        feature_name: Human-readable feature name for error messages
        feature: FEATURE_PLAN_REQUIREMENTS key; when given, the plan tables decide

    Returns:
        A FastAPI dependency function
    """

    async def plan_dependency(
        request: Request,
        db_session: AsyncSession = Depends(get_db_session),
    ):
        bypass = _check_mode_bypass(feature_name, feature)
        if bypass is not None:
            return bypass

        org_id = _client_org_id(request)
        if org_id is None:
            raise HTTPException(
                status_code=400,
                detail="Organization ID is required",
            )

        return await enforce_org_plan(org_id, required_plan, feature_name, db_session, feature)

    return plan_dependency


def require_feature_plan(feature: str, feature_name: str):
    """``require_plan`` by feature key alone (the plan comes from plans.py)."""
    return require_plan(FEATURE_PLAN_REQUIREMENTS.get(feature), feature_name, feature=feature)


def require_plan_for_usergroups(required_plan: PlanLevel | None, feature_name: str, feature: str | None = None):
    """
    Factory function that returns a FastAPI dependency to enforce plan requirements
    for usergroup routes. Resolves org_id from usergroup_id, path params, or query params.
    """

    async def plan_dependency(
        request: Request,
        db_session: AsyncSession = Depends(get_db_session),
    ):
        bypass = _check_mode_bypass(feature_name, feature)
        if bypass is not None:
            return bypass

        # Resource-derived org (usergroup_id) wins over client org_id
        resource_org_id = None
        usergroup_id_param = request.path_params.get("usergroup_id")
        if usergroup_id_param:
            from src.db.usergroups import UserGroup
            try:
                usergroup_id = int(usergroup_id_param)
                statement = select(UserGroup).where(UserGroup.id == usergroup_id)
                usergroup = (await db_session.execute(statement)).scalars().first()
                if usergroup:
                    resource_org_id = usergroup.org_id
            except (ValueError, TypeError):
                pass
        org_id = _reconcile_org_id(_client_org_id(request), resource_org_id)

        if org_id is None:
            # Fall through: these specialised wrappers are used on routers
            # whose routes sometimes carry the discriminator in the request
            # body (e.g. playground /start, /iterate) or via uuids that
            # reference org-scoped children (discussions, comments). The
            # handler's own RBAC still enforces tenant isolation; the plan
            # cap is a soft ceiling here, not the last line of defence.
            return True

        return await enforce_org_plan(org_id, required_plan, feature_name, db_session, feature)

    return plan_dependency


def require_plan_for_certifications(required_plan: PlanLevel | None, feature_name: str, feature: str | None = None):
    """
    Factory function that returns a FastAPI dependency to enforce plan requirements
    for certification routes. Resolves org_id from certification_uuid, course_uuid,
    or user_certification_uuid via their related course's org_id.
    """

    async def plan_dependency(
        request: Request,
        db_session: AsyncSession = Depends(get_db_session),
    ):
        bypass = _check_mode_bypass(feature_name, feature)
        if bypass is not None:
            return bypass

        path_params = request.path_params

        # Resource-derived org wins over client org_id
        resource_org_id = None
        if "certification_uuid" in path_params:
            from src.db.courses.certifications import Certifications
            from src.db.courses.courses import Course
            statement = select(Certifications).where(
                Certifications.certification_uuid == path_params["certification_uuid"]
            )
            cert = (await db_session.execute(statement)).scalars().first()
            if cert:
                course = (await db_session.execute(
                    select(Course).where(Course.id == cert.course_id)
                )).scalars().first()
                if course:
                    resource_org_id = course.org_id

        # Try course_uuid -> org_id
        if resource_org_id is None and "course_uuid" in path_params:
            from src.db.courses.courses import Course
            statement = select(Course).where(
                Course.course_uuid == path_params["course_uuid"]
            )
            course = (await db_session.execute(statement)).scalars().first()
            if course:
                resource_org_id = course.org_id

        # Try user_certification_uuid -> certification -> course -> org_id
        if resource_org_id is None and "user_certification_uuid" in path_params:
            from src.db.courses.certifications import Certifications, CertificateUser
            from src.db.courses.courses import Course
            statement = select(CertificateUser).where(
                CertificateUser.user_certification_uuid == path_params["user_certification_uuid"]
            )
            user_cert = (await db_session.execute(statement)).scalars().first()
            if user_cert:
                cert = (await db_session.execute(
                    select(Certifications).where(Certifications.id == user_cert.certification_id)
                )).scalars().first()
                if cert:
                    course = (await db_session.execute(
                        select(Course).where(Course.id == cert.course_id)
                    )).scalars().first()
                    if course:
                        resource_org_id = course.org_id

        org_id = _reconcile_org_id(_client_org_id(request), resource_org_id)

        if org_id is None:
            # Fall through: these specialised wrappers are used on routers
            # whose routes sometimes carry the discriminator in the request
            # body (e.g. playground /start, /iterate) or via uuids that
            # reference org-scoped children (discussions, comments). The
            # handler's own RBAC still enforces tenant isolation; the plan
            # cap is a soft ceiling here, not the last line of defence.
            return True

        return await enforce_org_plan(org_id, required_plan, feature_name, db_session, feature)

    return plan_dependency


def require_plan_for_community(required_plan: PlanLevel | None, feature_name: str, feature: str | None = None):
    """
    Factory function that returns a FastAPI dependency to enforce plan requirements
    for community routes. Can handle org_id from path params, query params, or look it up
    from community_uuid.

    Usage in router:
        dependencies=[Depends(require_plan_for_community("standard", "Communities"))]

    Args:
        required_plan: The minimum plan level required
        feature_name: Human-readable feature name for error messages

    Returns:
        A FastAPI dependency function
    """

    async def plan_dependency(
        request: Request,
        db_session: AsyncSession = Depends(get_db_session),
    ):
        bypass = _check_mode_bypass(feature_name, feature)
        if bypass is not None:
            return bypass

        # Resource-derived org (community_uuid) wins over client org_id
        resource_org_id = None
        community_uuid = request.path_params.get("community_uuid")
        if community_uuid:
            statement = select(Community).where(Community.community_uuid == community_uuid)
            community = (await db_session.execute(statement)).scalars().first()
            if community:
                resource_org_id = community.org_id
        org_id = _reconcile_org_id(_client_org_id(request), resource_org_id)

        if org_id is None:
            # Fall through: these specialised wrappers are used on routers
            # whose routes sometimes carry the discriminator in the request
            # body (e.g. playground /start, /iterate) or via uuids that
            # reference org-scoped children (discussions, comments). The
            # handler's own RBAC still enforces tenant isolation; the plan
            # cap is a soft ceiling here, not the last line of defence.
            return True

        return await enforce_org_plan(org_id, required_plan, feature_name, db_session, feature)

    return plan_dependency


def require_plan_for_paths(required_plan: PlanLevel | None, feature_name: str, feature: str | None = None):
    """Plan gate for learning path routes. Resolves the org from the path or
    course in the URL, else the client org_id. Routes whose org is only in the
    body (create) call ``check_org_plan`` themselves."""

    async def plan_dependency(
        request: Request,
        db_session: AsyncSession = Depends(get_db_session),
    ):
        bypass = _check_mode_bypass(feature_name, feature)
        if bypass is not None:
            return bypass

        path_params = request.path_params
        resource_org_id = None
        if "path_uuid" in path_params:
            from src.db.paths import Path
            path = (await db_session.execute(
                select(Path).where(Path.path_uuid == path_params["path_uuid"])
            )).scalars().first()
            if path:
                resource_org_id = path.org_id
        if resource_org_id is None and "course_uuid" in path_params:
            from src.db.courses.courses import Course
            resource_org_id = (await db_session.execute(
                select(Course.org_id).where(Course.course_uuid == path_params["course_uuid"])
            )).scalars().first()

        org_id = _reconcile_org_id(_client_org_id(request), resource_org_id)
        if org_id is None:
            return True

        return await enforce_org_plan(org_id, required_plan, feature_name, db_session, feature)

    return plan_dependency
