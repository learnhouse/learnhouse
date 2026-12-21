"""The rules for an organization's address (its slug, which is also its
subdomain) when it changes.

Validation is the signup rules (``services.onboarding.slugs``): a single DNS
label of at most 40 characters, not reserved, not a throwaway name on SaaS,
and free across every other organization. Where the Enterprise Edition keeps
former addresses (``ee.services.org_address``), those count as taken too, and
the org may take one of its own back.
"""

import logging
from typing import Optional

from fastapi import HTTPException, status
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.services.onboarding import slugs

logger = logging.getLogger(__name__)

# A change takes every member to a new address: a handful a day is plenty,
# and stops an admin script from burning through names other orgs want.
CHANGE_LIMIT = (5, 86400)

_MESSAGES = {
    "invalid": "Use 1 to 40 lowercase letters, numbers and dashes, starting and ending with a letter or number",
    "reserved": "This address is reserved",
    "not_allowed": "Please choose an address that reflects your organization's real name",
    "taken": "This address is not available",
    "current": "This is already your organization's address",
}


def _normalize(slug: Optional[str]) -> str:
    return (slug or "").strip().lower()


async def check_org_slug(org: Organization, slug: Optional[str], db_session: AsyncSession) -> dict:
    """Whether ``org`` can move to ``slug``: ``available``, a ``reason``
    (invalid, reserved, not_allowed, taken, current) and, when it can't, a free
    ``suggestion``. ``former`` marks one of the org's own old addresses."""
    from src.services.orgs import name_check

    wanted = _normalize(slug)
    reason = slugs.slug_problem(wanted)
    if reason is None and wanted == (org.slug or ""):
        reason = "current"
    if reason is None and name_check.check_enabled() and name_check.reasons(None, wanted):
        reason = "not_allowed"
    if reason is None and await slugs.is_taken(wanted, db_session, org_id=org.id):
        reason = "taken"
    former = False
    if reason is None:
        history = former_addresses()
        former = history is not None and await history.is_own_former(org.id, wanted, db_session)
    suggestion = None
    if reason in ("reserved", "taken", "not_allowed"):
        suggestion = await slugs.suggest_slug(wanted or org.name or "", db_session)
    return {"slug": wanted, "available": reason is None, "reason": reason, "suggestion": suggestion, "former": former}


async def validate_new_slug(org: Organization, slug: Optional[str], db_session: AsyncSession) -> str:
    """The normalized slug, or an HTTP error carrying ``SLUG_<REASON>``."""
    check = await check_org_slug(org, slug, db_session)
    if check["available"]:
        return check["slug"]
    reason = check["reason"]
    code = status.HTTP_409_CONFLICT if reason in ("taken", "reserved") else status.HTTP_400_BAD_REQUEST
    raise HTTPException(
        status_code=code,
        detail={"code": f"SLUG_{reason.upper()}", "message": _MESSAGES[reason], "suggestion": check["suggestion"]},
    )


def enforce_change_limit(org_id: int) -> None:
    """Per-org cap on changes. Fails open when Redis is unreachable."""
    from src.services.security.rate_limiting import check_rate_limit

    max_attempts, window = CHANGE_LIMIT
    try:
        allowed, _count, retry_after = check_rate_limit(f"org_slug_change:{org_id}", max_attempts, window)
    except Exception:
        logger.warning("Org slug change rate limit unavailable", exc_info=True)
        return
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "SLUG_CHANGE_LIMIT", "message": "This address was changed too many times today. Try again tomorrow."},
            headers={"Retry-After": str(retry_after)},
        )


async def member_ids(org_id: int, db_session: AsyncSession) -> list[int]:
    """Everyone whose cached session names the org's address."""
    return list((await db_session.execute(
        select(UserOrganization.user_id).where(UserOrganization.org_id == org_id)
    )).scalars().all())


def former_addresses():
    """The Enterprise Edition's record of former addresses, or None."""
    from src.core.ee_hooks import get_ee_module

    return get_ee_module("ee.services.org_address")


async def record_slug_change(db_session: AsyncSession, org_id: int, old_slug: str, new_slug: str) -> None:
    """Keep the old address pointing at the org where former addresses are
    kept (Enterprise Edition); nothing otherwise."""
    history = former_addresses()
    if history is not None:
        await history.record_slug_change(db_session, org_id, old_slug, new_slug)


def invalidate_after_slug_change(old_slug: str, new_slug: str, member_ids: list[int]) -> None:
    """Drop what still names the old address. The org-by-slug and course
    caches of both slugs also go through the commit hook; this repeats them so
    a missed hook can't leave the old slug answering, and adds the instance
    info (it carries the default org's slug) and the members' cached sessions
    (their role list carries the org's slug)."""
    from src.services.orgs.cache import invalidate_instance_info, invalidate_org_cache

    for slug in (old_slug, new_slug):
        invalidate_org_cache(slug)
    invalidate_instance_info()
    try:
        from src.routers.users import _get_redis_pool_client

        r = _get_redis_pool_client()
        if r is None:
            return
        keys = [f"session:{uid}" for uid in member_ids]
        for i in range(0, len(keys), 500):
            r.delete(*keys[i:i + 500])
    except Exception:
        logger.debug("Session cache invalidation after a slug change failed", exc_info=True)
