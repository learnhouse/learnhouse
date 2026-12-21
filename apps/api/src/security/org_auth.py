"""
Centralized organization authorization helpers.

All org membership and admin checks go through this module.
Backoffice bypass is baked in: backoffice staff pass every check automatically.
"""

import logging
from typing import Optional
from fastapi import HTTPException, status
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import NoInspectionAvailable
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.user_organizations import UserOrganization
from src.db.roles import Role
from src.db.users import APITokenUser
from src.core.session_memo import session_memo
from src.security.backoffice import is_user_backoffice_staff, backoffice_org_bypass_blocked
from src.security.rbac.constants import ADMIN_OR_MAINTAINER_ROLE_IDS

logger = logging.getLogger(__name__)


def _expired(row) -> bool:
    try:
        return bool(sa_inspect(row).expired_attributes)
    except NoInspectionAvailable:
        return False


def _membership_cache(db_session: AsyncSession) -> dict:
    cache = getattr(db_session, "_user_org_cache", None)
    if not isinstance(cache, dict):
        cache = db_session._user_org_cache = {}
    return cache


def _remembered(user_id: int, org_id: int, db_session: AsyncSession) -> Optional[list[UserOrganization]]:
    """The memoized rows, or None. A rollback (or a commit) since expires them:
    reading one then would load it outside an await and fail, so load again."""
    rows = _membership_cache(db_session).get((user_id, org_id))
    return None if rows is None or any(_expired(row) for row in rows) else rows


async def _membership_pairs(user_id: int, org_matches, db_session: AsyncSession):
    statement = (
        select(UserOrganization, Role)
        .outerjoin(Role, Role.id == UserOrganization.role_id)  # type: ignore[arg-type]
        .where(UserOrganization.user_id == user_id, org_matches)
    )
    return (await db_session.execute(statement)).all()


def _remember_memberships(user_id: int, org_id: int, pairs, db_session: AsyncSession) -> list[UserOrganization]:
    rows = [membership for membership, _ in pairs]
    # Keep only positive results so a membership added in this session can be seen.
    if rows:
        _membership_cache(db_session)[(user_id, org_id)] = rows
        memo = session_memo(db_session)
        if memo is not None:
            memo[("org_roles", user_id, org_id)] = {
                membership.role_id: role for membership, role in pairs
            }
    return rows


async def get_user_org_rows(user_id: int, org_id: int, db_session: AsyncSession) -> list[UserOrganization]:
    """The user's membership rows, memoized with their roles. Does not check backoffice."""
    existing = _remembered(user_id, org_id, db_session)
    if existing is not None:
        return existing
    pairs = await _membership_pairs(user_id, UserOrganization.org_id == org_id, db_session)
    return _remember_memberships(user_id, org_id, pairs, db_session)


async def load_user_org_pairs(user_id: int, org_ids, db_session: AsyncSession) -> dict[int, list]:
    """{org_id: [(membership, role)]} for several organizations in one query,
    memoized in this session as ``get_user_org_rows`` would."""
    pairs = await _membership_pairs(user_id, UserOrganization.org_id.in_(list(org_ids)), db_session)
    by_org: dict[int, list] = {}
    for membership, role in pairs:
        by_org.setdefault(membership.org_id, []).append((membership, role))
    for org_id, memberships in by_org.items():
        _remember_memberships(user_id, org_id, memberships, db_session)
    return by_org


async def prime_user_org_rows(user_id: int, org_ids: list[int], db_session: AsyncSession) -> None:
    """Batch the membership data for a listing that checks several organizations."""
    pending = {org_id for org_id in org_ids if _remembered(user_id, org_id, db_session) is None}
    if pending:
        await load_user_org_pairs(user_id, pending, db_session)


async def adopt_user_org_pairs(user_id: int, org_id: int, pairs: list, db_session: AsyncSession) -> None:
    """Memoize in this session membership rows another session loaded with
    ``load_user_org_pairs``, so the checks here don't select them again."""
    adopted = []
    for membership, role in pairs:
        role = await db_session.merge(role, load=False) if role is not None else None
        adopted.append((await db_session.merge(membership, load=False), role))
    _remember_memberships(user_id, org_id, adopted, db_session)


def roles_of_memberships(
    db_session: AsyncSession, user_id: int, org_id: int, memberships: list[UserOrganization]
) -> Optional[list[Role]]:
    """The roles held through ``memberships``, as loaded with them by
    ``get_user_org_rows``. None when they weren't loaded together, or a
    membership's role changed since (the caller then queries)."""
    memo = session_memo(db_session)
    by_role_id = memo.get(("org_roles", user_id, org_id)) if memo is not None else None
    if not isinstance(by_role_id, dict):
        return None
    role_ids = [getattr(m, "role_id", None) for m in memberships]
    if any(role_id not in by_role_id for role_id in role_ids):
        return None
    return [by_role_id[role_id] for role_id in role_ids if by_role_id[role_id] is not None]


async def get_user_org(user_id: int, org_id: int, db_session: AsyncSession) -> Optional[UserOrganization]:
    """Return the UserOrganization row, or None. Does NOT check backoffice."""
    rows = await get_user_org_rows(user_id, org_id, db_session)
    return rows[0] if rows else None


async def holds_admin_or_maintainer_role(user_id: int, org_id: int, db_session: AsyncSession) -> bool:
    """True if any of the user's membership rows in the org is admin/maintainer.
    Does NOT check backoffice."""
    rows = await get_user_org_rows(user_id, org_id, db_session)
    return any(row.role_id in ADMIN_OR_MAINTAINER_ROLE_IDS for row in rows)


async def is_org_member(user_id: int, org_id: int, db_session: AsyncSession) -> bool:
    """Check if user is a member of the org (or a backoffice staff member)."""
    if (await is_user_backoffice_staff(user_id, db_session) and not backoffice_org_bypass_blocked(user_id)):
        logger.debug("Backoffice bypass: user %s accessed org %s", user_id, org_id)
        return True
    return await get_user_org(user_id, org_id, db_session) is not None


async def is_org_admin(user_id: int, org_id: int, db_session: AsyncSession) -> bool:
    """Check if user is an admin/maintainer of the org (or a backoffice staff member)."""
    if (await is_user_backoffice_staff(user_id, db_session) and not backoffice_org_bypass_blocked(user_id)):
        logger.debug("Backoffice bypass: user %s accessed org %s", user_id, org_id)
        return True
    user_org = await get_user_org(user_id, org_id, db_session)
    return user_org is not None and user_org.role_id in ADMIN_OR_MAINTAINER_ROLE_IDS


async def get_user_org_role(user_id: int, org_id: int, db_session: AsyncSession) -> Optional[Role]:
    """Return the user's Role in the org, or None. Does NOT check backoffice."""
    user_org = await get_user_org(user_id, org_id, db_session)
    if not user_org:
        return None
    roles = roles_of_memberships(db_session, user_id, org_id, [user_org])
    if roles is not None:
        return roles[0] if roles else None
    statement = select(Role).where(Role.id == user_org.role_id)
    return (await db_session.execute(statement)).scalars().first()


async def enforce_org_mfa(user_id: int, org_id: int, db_session: AsyncSession) -> None:
    """Apply the org's per-access session policies, if it has any.

    Despite the historical name, this is the single seam through which **all**
    org-level session policies are enforced at a request gate:

    * the "require two-factor" policy (:mod:`src.services.orgs.mfa_policy`), and
    * the auth-method / session-sharing policy
      (:mod:`src.services.orgs.auth_policy`): which methods may access the org
      and whether a central/foreign session is accepted.

    Every ``require_*`` gate and every additive call site funnels through here,
    so folding both policies in keeps them enforced in lockstep with one edit.
    Kept out of :func:`is_org_member` / :func:`is_org_admin` on purpose: those are
    plain predicates used to *shape* results (search scoping, admin-only fields),
    and raising from inside them would turn a presentation decision into a 403.
    Both policies are no-ops under default config.
    """
    from src.services.orgs.mfa_policy import enforce_org_mfa_policy
    from src.services.orgs.auth_policy import enforce_org_auth_policy

    await enforce_org_mfa_policy(db_session, user_id, org_id)
    await enforce_org_auth_policy(db_session, user_id, org_id)


async def require_org_membership(user_id: int, org_id: int, db_session: AsyncSession) -> None:
    """Raise 403 if user is not an org member and not a backoffice staff member."""
    if not await is_org_member(user_id, org_id, db_session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this organization",
        )
    await enforce_org_mfa(user_id, org_id, db_session)


async def require_org_admin(user_id: int, org_id: int, db_session: AsyncSession) -> None:
    """Raise 403 if user is not an org admin/maintainer and not a backoffice staff member."""
    if not await is_org_admin(user_id, org_id, db_session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization administrators and maintainers can perform this action",
        )
    await enforce_org_mfa(user_id, org_id, db_session)


async def verify_org_membership(user_id: int, org_id: int, db_session: AsyncSession) -> None:
    """Gate of the org reporting surfaces (per-student audit, analytics):
    403 unless the user belongs to the org. Backoffice staff pass without the org's
    session policies; members go through them.

    Prevents cross-org data access (IDOR) by ensuring the requesting user
    actually belongs to the org whose data they are querying.
    """
    if (await is_user_backoffice_staff(user_id, db_session) and not backoffice_org_bypass_blocked(user_id)):
        return

    membership = (await db_session.execute(
        select(UserOrganization).where(
            UserOrganization.user_id == user_id,
            UserOrganization.org_id == org_id,
        )
    )).scalars().first()
    if not membership:
        raise HTTPException(status_code=403, detail="Not a member of this organization")
    await enforce_org_mfa(user_id, org_id, db_session)


async def verify_org_admin(user_id: int, org_id: int, db_session: AsyncSession) -> None:
    """403 unless the user's role in this org grants
    ``organizations.action_update`` (admins, maintainers, custom roles with
    that right). Backoffice staff pass.

    Scoped to the org being accessed, not any org the user belongs to.
    """
    if (await is_user_backoffice_staff(user_id, db_session) and not backoffice_org_bypass_blocked(user_id)):
        return

    membership = (await db_session.execute(
        select(UserOrganization).where(
            UserOrganization.user_id == user_id,
            UserOrganization.org_id == org_id,
        )
    )).scalars().first()
    if not membership:
        raise HTTPException(status_code=403, detail="Admin access required for this organization")

    role = (await db_session.execute(
        select(Role).where(Role.id == membership.role_id)
    )).scalars().first()
    if not role:
        raise HTTPException(status_code=403, detail="Admin access required for this organization")

    if role.rights:
        rights = role.rights
        org_rights = rights.get("organizations") if isinstance(rights, dict) else getattr(rights, "organizations", None)
        if org_rights:
            has_update = org_rights.get("action_update", False) if isinstance(org_rights, dict) else getattr(org_rights, "action_update", False)
            if has_update:
                await enforce_org_mfa(user_id, org_id, db_session)
                return

    raise HTTPException(status_code=403, detail="Admin access required for this organization")


async def require_org_role_permission(
    user_id: int,
    org_id: int,
    db_session: AsyncSession,
    resource: str,
    action: str,
    fallback_role_ids: frozenset = ADMIN_OR_MAINTAINER_ROLE_IDS,
) -> None:
    """
    Check that the user has a specific permission via their org role's rights dict.
    Backoffice staff bypass entirely.

    Args:
        resource: e.g. 'roles', 'courses'
        action: e.g. 'action_create', 'action_read'
        fallback_role_ids: allowed role IDs when rights dict is absent
    """
    if (await is_user_backoffice_staff(user_id, db_session) and not backoffice_org_bypass_blocked(user_id)):
        logger.debug("Backoffice bypass: user %s accessed org %s", user_id, org_id)
        return

    user_org = await get_user_org(user_id, org_id, db_session)
    if not user_org:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this organization",
        )

    role = (await db_session.execute(select(Role).where(Role.id == user_org.role_id))).scalars().first()
    if not role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role in this organization could not be determined",
        )

    if role.rights and isinstance(role.rights, dict):
        resource_rights = role.rights.get(resource, {})
        if not resource_rights.get(action, False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You don't have permission to perform this action ({resource}.{action})",
            )
    else:
        if role.id not in fallback_role_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin or Maintainer role required for this action",
            )

    # Applied last, once the role permission itself has passed. Running it
    # earlier would also mean issuing DB queries in the middle of the role
    # lookup, which is both wasteful and surprising.
    await enforce_org_mfa(user_id, org_id, db_session)


async def require_org_create_permission(
    current_user,
    org_id: int,
    db_session: AsyncSession,
    resource: str,
) -> None:
    """Gate creating a top-level ``resource`` (e.g. ``"courses"``) in ``org_id``.

    Complements ``check_resource_access(..., "<type>_x", CREATE)``, whose
    placeholder carries no org and so accepts a role held in any org. API
    tokens are rights-checked there already; here they are pinned to their org.
    """
    if isinstance(current_user, APITokenUser):
        if current_user.org_id != org_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API token cannot access resources outside its organization",
            )
        return
    await require_org_role_permission(
        current_user.id, org_id, db_session, resource, "action_create"
    )


async def org_owns_account(user_id: int, org_id: int, db_session: AsyncSession) -> bool:
    """Whether ``org_id`` may act on the *identity* of ``user_id``.

    A user row is global. An org that is the account's only organization is
    effectively its home and may change its email, reset its two-factor or
    scrub it; an account that also belongs to other orgs (or is a platform
    backoffice) is not any one org's to rewrite; otherwise joining a second
    org would hand that org's admins the keys to the first.
    """
    if await is_user_backoffice_staff(user_id, db_session):
        return False
    other = (await db_session.execute(
        select(UserOrganization.org_id).where(
            UserOrganization.user_id == user_id,
            UserOrganization.org_id != org_id,
        ).limit(1)
    )).scalars().first()
    return other is None


async def require_org_destroy_right(user_id: int, org_id: int, db_session: AsyncSession) -> None:
    """Deleting an org, wiping its content or emptying its members takes
    ``organizations.delete``; admin-or-maintainer status alone is not enough."""
    await require_org_role_permission(user_id, org_id, db_session, "organizations", "action_delete")
