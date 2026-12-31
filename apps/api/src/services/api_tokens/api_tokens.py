import secrets
from contextlib import contextmanager
from typing import Iterator, List, Optional
from uuid import uuid4
from datetime import datetime
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from fastapi import HTTPException, Request, status

from src.core.ee_hooks import audit_event
from src.db.api_tokens import (
    APIToken,
    APITokenCreate,
    APITokenCreatedResponse,
    APITokenRead,
    APITokenUpdate,
)
from src.db.organizations import Organization
from src.db.users import PublicUser, AnonymousUser, APITokenUser
from src.db.roles import Rights
from src.security.rbac.rbac import (
    authorization_verify_if_user_is_anon,
)
from src.security.org_auth import (
    is_org_member,
    require_org_role_permission,
    get_user_org_role,
)
from src.security.backoffice import is_user_backoffice_staff
from src.security.security import (
    security_hash_token,
    security_token_needs_rehash,
    security_verify_token,
    security_verify_token_async,
)


# Token generation constants
TOKEN_PREFIX = "lh_"
TOKEN_BYTES = 32  # 256 bits of entropy


def generate_api_token() -> tuple[str, str, str]:
    """
    Generate a new API token.

    Returns:
        tuple: (full_token, token_prefix, token_hash)
        - full_token: The complete token to return to the user (only shown once!)
        - token_prefix: First 12 characters of the token for display
        - token_hash: SHA-256 hash of the token for storage
    """
    random_part = secrets.token_urlsafe(TOKEN_BYTES)
    full_token = f"{TOKEN_PREFIX}{random_part}"
    token_prefix = full_token[:12]
    token_hash = security_hash_token(full_token)
    return full_token, token_prefix, token_hash


def hash_token(token: str) -> str:
    return security_hash_token(token)


def _block_api_tokens(current_user) -> None:
    """Block API tokens from managing other API tokens.

    SECURITY: Allowing a token to create / read / update / revoke other tokens
    is a privilege-escalation surface: a low-rights token could spawn a
    higher-rights one, or revoke the admin's active token. Token management
    is a human/admin action and must stay behind user authentication.
    """
    if isinstance(current_user, APITokenUser):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API tokens cannot manage other API tokens. Use user authentication.",
        )


def _parse_expires_at(value: str) -> datetime:
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def _validate_expires_at(value: Optional[str]) -> None:
    """400 unless ``expires_at`` is empty or an ISO 8601 datetime.

    Authentication refuses a token whose expiry cannot be parsed, so a bad
    value must be caught here rather than minting a token that never works.
    """
    if not value:
        return
    try:
        _parse_expires_at(value)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="expires_at must be an ISO 8601 datetime",
        )


def verify_token(provided_token: str, stored_hash: str) -> bool:
    """
    Verify a token against its stored hash using timing-safe comparison.

    Args:
        provided_token: The token provided in the request
        stored_hash: The hash stored in the database

    Returns:
        bool: True if the token is valid
    """
    return security_verify_token(provided_token, stored_hash)



def _audit_fields(token) -> dict:
    """What an audit log entry compares on a token (never its hash)."""
    return {
        "name": token.name,
        "description": token.description,
        "rights": token.rights,
        "expires_at": str(token.expires_at) if token.expires_at else None,
        "is_active": token.is_active,
    }

async def create_api_token(
    request: Request,
    db_session: AsyncSession,
    token_data: APITokenCreate,
    org_id: int,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> APITokenCreatedResponse:
    """
    Create a new API token for an organization.

    Args:
        request: FastAPI request object
        db_session: Database session
        token_data: Token creation data
        org_id: Organization ID
        current_user: The authenticated user creating the token

    Returns:
        APITokenCreatedResponse: The created token with the full token value (only time it's shown!)
    """
    _block_api_tokens(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(current_user.id)

    # VERIFICATION 2: Check if the organization exists
    statement = select(Organization).where(Organization.id == org_id)
    organization = (await db_session.execute(statement)).scalars().first()

    if not organization:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    # VERIFICATION 3+4: Membership + permission (backoffice staff bypass)
    await require_org_role_permission(current_user.id, org_id, db_session, "roles", "action_create")

    # VERIFICATION 5: Validate token name
    if not token_data.name or token_data.name.strip() == "":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token name is required and cannot be empty",
        )

    if len(token_data.name.strip()) > 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token name cannot exceed 100 characters",
        )

    # VERIFICATION 6: Check for duplicate token name in organization
    statement = select(APIToken).where(
        APIToken.name == token_data.name.strip(),
        APIToken.org_id == org_id,
        APIToken.is_active == True
    )
    existing_token = (await db_session.execute(statement)).scalars().first()

    if existing_token:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An active API token with the name '{token_data.name}' already exists in this organization",
        )

    _validate_expires_at(token_data.expires_at)

    # VERIFICATION 7: Validate rights structure if provided
    if token_data.rights:
        user_role = await get_user_org_role(current_user.id, org_id, db_session)
        user_rights = user_role.rights if user_role else None
        await validate_rights_structure(token_data.rights, user_rights)

    # Generate the token
    full_token, token_prefix, token_hash = generate_api_token()

    # Create the token record
    now = str(datetime.now())
    api_token = APIToken(
        token_uuid=f"apitoken_{uuid4()}",
        name=token_data.name.strip(),
        description=token_data.description,
        token_prefix=token_prefix,
        token_hash=token_hash,
        org_id=org_id,
        rights=token_data.rights.model_dump() if isinstance(token_data.rights, Rights) else token_data.rights,
        created_by_user_id=current_user.id,
        creation_date=now,
        update_date=now,
        expires_at=token_data.expires_at,
        is_active=True,
    )

    db_session.add(api_token)
    await db_session.commit()
    await db_session.refresh(api_token)
    audit_event(
        request, action="security.api_token.created", org_id=org_id, actor=current_user,
        target_type="api_token", target_id=api_token.token_uuid, target_name=api_token.name,
        before={}, after=_audit_fields(api_token),
    )

    # Return the created response with the full token (only time it's shown!)
    return APITokenCreatedResponse(
        token=full_token,
        token_uuid=api_token.token_uuid,
        name=api_token.name,
        description=api_token.description,
        token_prefix=api_token.token_prefix,
        org_id=api_token.org_id,
        rights=api_token.rights,
        created_by_user_id=api_token.created_by_user_id,
        creation_date=api_token.creation_date,
        expires_at=api_token.expires_at,
    )


async def list_api_tokens(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> List[APITokenRead]:
    """List all API tokens for an organization."""
    _block_api_tokens(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(current_user.id)

    # VERIFICATION 2: Check if the organization exists
    statement = select(Organization).where(Organization.id == org_id)
    organization = (await db_session.execute(statement)).scalars().first()

    if not organization:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    # VERIFICATION 3+4: Membership + permission (backoffice staff bypass)
    await require_org_role_permission(current_user.id, org_id, db_session, "roles", "action_read")

    # Get all tokens for the organization
    statement = select(APIToken).where(
        APIToken.org_id == org_id
    ).order_by(APIToken.creation_date.desc())  # type: ignore

    tokens = (await db_session.execute(statement)).scalars().all()

    return [APITokenRead(**token.model_dump()) for token in tokens]


async def get_api_token(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    token_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> APITokenRead:
    """Get a specific API token by UUID."""
    _block_api_tokens(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(current_user.id)

    # VERIFICATION 2+3: Membership + permission (backoffice staff bypass).
    # Reading a token record must require the same 'roles' read permission as
    # listing them; otherwise any low-privilege org member could enumerate
    # token metadata (rights, creator, expiry) by guessing UUIDs.
    await require_org_role_permission(current_user.id, org_id, db_session, "roles", "action_read")

    # VERIFICATION 4: Get the token
    statement = select(APIToken).where(
        APIToken.token_uuid == token_uuid,
        APIToken.org_id == org_id
    )
    token = (await db_session.execute(statement)).scalars().first()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="API token not found",
        )

    return APITokenRead(**token.model_dump())


async def update_api_token(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    token_uuid: str,
    token_data: APITokenUpdate,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> APITokenRead:
    """Update an API token."""
    _block_api_tokens(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(current_user.id)

    # VERIFICATION 2+3: Membership + permission (backoffice staff bypass)
    await require_org_role_permission(current_user.id, org_id, db_session, "roles", "action_update")

    # VERIFICATION 4: Get the token
    statement = select(APIToken).where(
        APIToken.token_uuid == token_uuid,
        APIToken.org_id == org_id
    )
    token = (await db_session.execute(statement)).scalars().first()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="API token not found",
        )

    # A revoked token stays revoked; editing it would only mislead.
    if not token.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot update a revoked token",
        )

    # Same name rules as creation: the column holds 100 characters (longer
    # failed as a 500) and active names are unique within the org.
    if token_data.name is not None:
        name = token_data.name.strip()
        if not name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Token name is required and cannot be empty",
            )
        if len(name) > 100:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Token name cannot exceed 100 characters",
            )
        duplicate = (await db_session.execute(
            select(APIToken).where(
                APIToken.name == name,
                APIToken.org_id == org_id,
                APIToken.is_active == True,  # noqa: E712
                APIToken.id != token.id,
            )
        )).scalars().first()
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"An active API token with the name '{name}' already exists in this organization",
            )
        token_data.name = name

    _validate_expires_at(token_data.expires_at)

    # VERIFICATION 5: Validate rights if being updated
    if token_data.rights:
        user_role = await get_user_org_role(current_user.id, org_id, db_session)
        user_rights = user_role.rights if user_role else None
        await validate_rights_structure(token_data.rights, user_rights)

    before = _audit_fields(token)
    # Update fields. ``null`` (or "") clears the two optional fields; for the
    # others it means "leave as is", as before.
    update_data = token_data.model_dump(exclude_unset=True)
    for key, value in update_data.items():
        if key in ("expires_at", "description") and not value:
            setattr(token, key, None)
        elif value is not None:
            if key == "rights" and isinstance(value, Rights):
                value = value.model_dump()
            setattr(token, key, value)

    token.update_date = str(datetime.now())

    db_session.add(token)
    await db_session.commit()
    await db_session.refresh(token)
    audit_event(
        request, action="security.api_token.updated", org_id=org_id, actor=current_user,
        target_type="api_token", target_id=token.token_uuid, target_name=token.name,
        before=before, after=_audit_fields(token),
    )

    return APITokenRead(**token.model_dump())


async def revoke_api_token(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    token_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> dict:
    """Revoke (soft delete) an API token."""
    _block_api_tokens(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(current_user.id)

    # VERIFICATION 2+3: Membership + permission (backoffice staff bypass)
    await require_org_role_permission(current_user.id, org_id, db_session, "roles", "action_delete")

    # VERIFICATION 4: Get the token
    statement = select(APIToken).where(
        APIToken.token_uuid == token_uuid,
        APIToken.org_id == org_id
    )
    token = (await db_session.execute(statement)).scalars().first()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="API token not found",
        )

    # Revoke the token
    token.is_active = False
    token.update_date = str(datetime.now())

    db_session.add(token)
    await db_session.commit()
    audit_event(
        request, action="security.api_token.revoked", org_id=org_id, actor=current_user,
        target_type="api_token", target_id=token.token_uuid, target_name=token.name,
    )

    return {"message": "API token revoked successfully"}


async def regenerate_api_token(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    token_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> APITokenCreatedResponse:
    """
    Regenerate the secret for an API token.
    The old token will no longer work.
    """
    _block_api_tokens(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(current_user.id)

    # VERIFICATION 2+3: Membership + permission (backoffice staff bypass)
    await require_org_role_permission(current_user.id, org_id, db_session, "roles", "action_update")

    # VERIFICATION 4: Get the token
    statement = select(APIToken).where(
        APIToken.token_uuid == token_uuid,
        APIToken.org_id == org_id
    )
    token = (await db_session.execute(statement)).scalars().first()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="API token not found",
        )

    if not token.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot regenerate a revoked token",
        )

    # A new secret is the token's full authority in the caller's hands, so only
    # its creator, or someone who already holds every right it carries, gets it.
    if token.created_by_user_id != current_user.id and not await is_user_backoffice_staff(
        current_user.id, db_session
    ):
        caller_role = await get_user_org_role(current_user.id, org_id, db_session)
        if cap_token_rights(token.rights, caller_role) != _rights_dict(token.rights):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You can only regenerate tokens you created or whose rights you hold yourself",
            )

    # Generate new token secret
    full_token, token_prefix, token_hash = generate_api_token()

    # Update the token
    token.token_prefix = token_prefix
    token.token_hash = token_hash
    token.update_date = str(datetime.now())

    db_session.add(token)
    await db_session.commit()
    await db_session.refresh(token)
    audit_event(
        request, action="security.api_token.regenerated", org_id=org_id, actor=current_user,
        target_type="api_token", target_id=token.token_uuid, target_name=token.name,
    )

    # Return with the new full token
    return APITokenCreatedResponse(
        token=full_token,
        token_uuid=token.token_uuid,
        name=token.name,
        description=token.description,
        token_prefix=token.token_prefix,
        org_id=token.org_id,
        rights=token.rights,
        created_by_user_id=token.created_by_user_id,
        creation_date=token.creation_date,
        expires_at=token.expires_at,
    )


async def _require_api_access_plan(org_id: int, db_session: AsyncSession) -> None:
    """403 unless ``org_id``'s plan still includes API access.

    Same check (and same plan floor) as the token-management routes; self-
    hosted modes bypass it there and here alike.
    """
    from src.security.features_utils.plan_check import check_org_plan
    from src.security.features_utils.plans import FEATURE_PLAN_REQUIREMENTS

    try:
        await check_org_plan(
            org_id, FEATURE_PLAN_REQUIREMENTS["api_tokens"], "API Access", db_session, feature="api_tokens"
        )
    except HTTPException as e:
        if e.status_code == status.HTTP_403_FORBIDDEN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"API token rejected: {e.detail}",
            )
        # No plan on record for the org: refuse rather than assume access.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API token rejected: the organization's plan does not include API access.",
        )


async def _api_token_is_live(api_token: APIToken, db_session: AsyncSession) -> bool:
    """Whether an active token may still act: not expired, plan still includes
    API access (403 otherwise), creator still a member of the org."""
    # An expiry we cannot read fails closed: the admin meant the token to stop
    # working at some point.
    if api_token.expires_at:
        try:
            expires_at = _parse_expires_at(api_token.expires_at)
            now = datetime.now(expires_at.tzinfo)
        except (ValueError, TypeError, AttributeError):
            return False
        if now > expires_at:
            return False

    # API access is a plan feature, so a token minted while the org was on a
    # qualifying plan stops working once the org drops below it.
    await _require_api_access_plan(api_token.org_id, db_session)

    # A token acts with its creator's standing in the org: once the creator
    # has left (or been removed from) the org, the token stops working.
    return await is_org_member(api_token.created_by_user_id, api_token.org_id, db_session)


def _rights_dict(rights) -> dict:
    """Token rights as a plain ``{bucket: {perm: value}}`` dict."""
    if not rights:
        return {}
    if isinstance(rights, Rights):
        return rights.model_dump()
    return {
        bucket: perms.model_dump() if hasattr(perms, "model_dump") else perms
        for bucket, perms in rights.items()
    }


def cap_token_rights(token_rights, role) -> dict:
    """``token_rights`` limited to what ``role`` grants right now.

    Rights are capped against the creator's role when a token is created or
    edited, but roles change afterwards: a demoted creator's token must not
    keep the rights it was minted with. A permission survives only when the
    token grants it as a boolean ``True`` and the role holds it too (token-only
    buckets are capped by the closest role bucket, as at creation). A role with
    no rights object is judged like ``require_org_role_permission`` judges it:
    Admin/Maintainer hold everything, any other role nothing.
    """
    from src.security.rbac.constants import ADMIN_OR_MAINTAINER_ROLE_IDS

    role_rights = _rights_dict(getattr(role, "rights", None))
    unrestricted = role is not None and not role_rights and role.id in ADMIN_OR_MAINTAINER_ROLE_IDS
    capped: dict = {}
    for bucket, perms in _rights_dict(token_rights).items():
        if not isinstance(perms, dict):
            capped[bucket] = {}
            continue
        cap_key = bucket if bucket in role_rights else _TOKEN_BUCKET_CAPS.get(bucket)
        role_perms = role_rights.get(cap_key) if cap_key else None
        capped[bucket] = {
            perm: value is True and (
                unrestricted or (isinstance(role_perms, dict) and bool(role_perms.get(perm)))
            )
            for perm, value in perms.items()
        }
    return capped


async def _with_creator_capped_rights(api_token: APIToken, db_session: AsyncSession) -> APIToken:
    """The token as it may act now: its rights capped by its creator's current
    role in the org. The stored row is never modified; when the cap removes
    anything, a detached copy carrying the capped rights is returned instead."""
    rights = getattr(api_token, "rights", None)
    if not rights:
        return api_token
    role = await get_user_org_role(api_token.created_by_user_id, api_token.org_id, db_session)
    capped = cap_token_rights(rights, role)
    if capped == _rights_dict(rights):
        return api_token
    return APIToken(**{**api_token.model_dump(), "rights": capped})


async def get_live_api_token(token_id: int, db_session: AsyncSession) -> Optional[APIToken]:
    """The token with ``token_id`` if it could still authenticate a request now.

    For credentials a token issued earlier (a sign-in link) that must stop
    working once the token is revoked, expires or loses its plan.
    """
    api_token = (
        await db_session.execute(
            select(APIToken).where(
                APIToken.id == token_id,
                APIToken.is_active == True,  # noqa: E712
            )
        )
    ).scalars().first()
    if api_token is None:
        return None
    try:
        if not await _api_token_is_live(api_token, db_session):
            return None
    except HTTPException:
        return None
    return await _with_creator_capped_rights(api_token, db_session)


# How often a busy token's last_used_at is written. Every request used to
# write it, so an integration calling the API in a loop updated the same row
# many times a second.
LAST_USED_WRITE_INTERVAL_SECONDS = 300


def last_used_is_stale(last_used_at: Optional[str], now: Optional[datetime] = None) -> bool:
    """Whether ``last_used_at`` is old enough (or missing or unreadable) to write again."""
    if not last_used_at:
        return True
    try:
        last = datetime.fromisoformat(str(last_used_at))
    except ValueError:
        return True
    now = now or datetime.now()
    if last.tzinfo is not None:
        # A naive ``now`` is local time, which astimezone() understands.
        now = now.astimezone(last.tzinfo)
    return (now - last).total_seconds() >= LAST_USED_WRITE_INTERVAL_SECONDS


# Tokens whose last_used_at this process is writing right now. When a script
# makes many requests at once they all find it out of date together, and would
# all update the same row: each waits for the one before it, holding a database
# connection, until none are left for anyone else.
_last_used_writes: set[str] = set()


@contextmanager
def last_used_write(token_uuid: str) -> Iterator[bool]:
    """Yields True to one caller at a time per token; the others skip the write."""
    if token_uuid in _last_used_writes:
        yield False
        return
    _last_used_writes.add(token_uuid)
    try:
        yield True
    finally:
        _last_used_writes.discard(token_uuid)


async def validate_api_token_for_auth(
    token: str,
    db_session: AsyncSession,
) -> Optional[APIToken]:
    """
    Validate an API token for authentication purposes.
    Updates last_used_at on successful validation.

    Args:
        token: The full token string (lh_...)
        db_session: Database session

    Returns:
        APIToken if valid, None otherwise
    """
    if not token.startswith(TOKEN_PREFIX):
        return None

    statement = select(APIToken).where(
        APIToken.token_prefix == token[:12],
        APIToken.is_active == True,  # noqa: E712
    )
    candidates = (await db_session.execute(statement)).scalars().all()
    api_token = None
    for candidate in candidates:
        if await security_verify_token_async(token, candidate.token_hash):
            api_token = candidate
            break

    if not api_token:
        return None

    if not await _api_token_is_live(api_token, db_session):
        return None

    # Update last_used_at (at most every few minutes) and opportunistically
    # upgrade legacy hashes.
    try:
        rehash = security_token_needs_rehash(api_token.token_hash)
        if rehash or last_used_is_stale(api_token.last_used_at):
            with last_used_write(api_token.token_uuid) as mine:
                if mine:
                    api_token.last_used_at = str(datetime.now())
                    if rehash:
                        api_token.token_hash = security_hash_token(token)
                    db_session.add(api_token)
                    await db_session.commit()
                    await db_session.refresh(api_token)
    except Exception:
        # Don't fail validation just because we couldn't update last_used_at
        pass

    return await _with_creator_capped_rights(api_token, db_session)


# Token rights buckets that roles don't have, and the role bucket that caps them.
_TOKEN_BUCKET_CAPS = {
    "certifications": "courses",
    "payments": "organizations",
    "search": "courses",
    # Newsletter lists, audiences and campaigns (EE): org-level data.
    "newsletter": "organizations",
    # CRM integrations (EE): status, mapping, syncs. Org-level data.
    "crm": "organizations",
    # Agent API (EE): conversations with Atlas and the copilot; "update" lets
    # the token approve the agent's risky actions itself. Org-level.
    "agent": "organizations",
    # Required training (EE): rules, assignments and everyone's status.
    "training": "organizations",
}


async def validate_rights_structure(
    rights: Optional[Rights | dict],
    user_rights: Optional[Rights | dict],
) -> None:
    """
    Validate the rights structure and ensure token rights don't exceed user rights.

    Args:
        rights: The rights to validate
        user_rights: The creating user's rights
    """
    if not rights:
        return

    # Convert to dict if needed
    if isinstance(rights, Rights):
        rights_dict = rights.model_dump()
    else:
        rights_dict = rights

    # Validate required keys - API tokens are restricted to specific resources
    required_rights = [
        'courses', 'activities', 'coursechapters', 'folders', 'media',
        'certifications', 'usergroups', 'payments', 'search'
    ]

    for required_right in required_rights:
        if required_right not in rights_dict:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Missing required right: {required_right}",
            )

        if not isinstance(rights_dict[required_right], dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Right '{required_right}' must be a JSON object",
            )

    # Every flag is a boolean: a truthy non-bool (``1``, ``"yes"``) would slip
    # past the cap below and still read as granted to a permission lookup. A
    # non-object extra bucket grants nothing to any reader and is left alone.
    for right_key, right_data in rights_dict.items():
        if not isinstance(right_data, dict):
            continue
        for perm_key, perm_value in right_data.items():
            if not isinstance(perm_value, bool):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Permission '{perm_key}' for '{right_key}' must be a boolean",
                )

    # Check that token rights don't exceed user rights
    if user_rights:
        user_rights_dict = user_rights.model_dump() if isinstance(user_rights, Rights) else user_rights

        for right_key, right_permissions in rights_dict.items():
            # Token-only buckets have no role counterpart; cap them by the
            # closest role bucket so they can't be granted unchecked.
            cap_key = right_key if right_key in user_rights_dict else _TOKEN_BUCKET_CAPS.get(right_key)
            # A bucket the creator's role does not carry (e.g. a custom role
            # saved before "assignments" existed) is a bucket they do not hold.
            user_right_permissions = user_rights_dict.get(cap_key) if cap_key else None
            if not isinstance(right_permissions, dict):
                continue

            for perm_key, perm_value in right_permissions.items():
                if perm_value:
                    # The user must explicitly hold this permission to grant
                    # it. Previously, if the permission key was absent from
                    # the user's own rights object the check was skipped,
                    # letting a user mint a token with a permission they do
                    # not possess. Treat absent/false alike as not-granted.
                    user_has_perm = (
                        isinstance(user_right_permissions, dict)
                        and bool(user_right_permissions.get(perm_key))
                    )
                    if not user_has_perm:
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail=f"Cannot grant '{perm_key}' permission for '{right_key}' as you don't have this permission yourself",
                        )
