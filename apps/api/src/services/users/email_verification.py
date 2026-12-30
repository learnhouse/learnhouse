"""
Email verification service for verifying user email addresses.

Uses Redis to store verification tokens with 1-hour TTL.
Supports both org-based and org-less (platform) signups.
"""
import asyncio
from datetime import datetime, timezone
import json
import os
import secrets
import re

import redis
from fastapi import HTTPException, Request
from pydantic import EmailStr
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization, OrganizationRead
from src.db.users import User, UserRead
from config.config import get_learnhouse_config
from src.services.users.emails import send_email_verification_email
from src.services.email.utils import (
    get_base_url_from_request,
    get_trusted_base_url_from_request,
)
from src.services.security.rate_limiting import check_verification_resend_rate_limit
from src.services.webhooks.dispatch import dispatch_webhooks


# Token expiration time in seconds (1 hour)
TOKEN_TTL_SECONDS = 60 * 60

# Sentinel value for users who sign up without an organization
NO_ORG_UUID = "none"


# The message when verifying proved a previously unproven inbox and dropped a
# password set before that: the caller tells the person to set a new one.
INBOX_CLAIMED = "Email verified. Set a new password to sign in with one."


def get_redis_connection() -> redis.Redis:
    """Get Redis connection from config."""
    LH_CONFIG = get_learnhouse_config()
    redis_conn_string = LH_CONFIG.redis_config.redis_connection_string

    if not redis_conn_string:
        raise HTTPException(
            status_code=500,
            detail="Redis connection string not found",
        )

    r = redis.Redis.from_url(redis_conn_string)

    if not r:
        raise HTTPException(
            status_code=500,
            detail="Could not connect to Redis",
        )

    return r


def _normalize_email(email: str | None) -> str:
    return (email or "").strip().lower()


# Where to land after verifying: a relative path on the host the link points
# at (the page someone was trying to reach when they signed up, such as a
# course). Anything that could leave the host is dropped.
_NEXT_PATH_RE = re.compile(r"/(?![/\\])[A-Za-z0-9\-._~!$&'()*+,;=:@%/?#\[\]]*")
MAX_NEXT_PATH = 512


def safe_next_path(value: object) -> str | None:
    """``value`` when it is a same-host relative path, else None."""
    if not isinstance(value, str) or not value or len(value) > MAX_NEXT_PATH:
        return None
    return value if _NEXT_PATH_RE.fullmatch(value) else None


def verification_next_path(user_uuid: str, org_uuid: str, token: str) -> str | None:
    """The post-verification destination stored with a token, read before the
    token is consumed. None when absent, unreadable or unsafe."""
    try:
        raw = get_redis_connection().get(f"email_verification:{user_uuid}:org:{org_uuid}:token:{token}")
        return safe_next_path(json.loads(raw).get("next")) if raw else None
    except Exception:
        return None


async def invitee_email_branding(request: Request, db_session: AsyncSession, email: str, org: Organization) -> dict:
    """``{"lang", "org_name"}`` of the inviting org for an address it invited
    (not a member yet), else ``{}``. Only the copy: the link's host stays the
    platform's, which the org can't read."""
    from src.services.email.branding import resolve_org_email_branding
    from src.services.orgs.invitations.apply import has_pending_invite

    if not await has_pending_invite(db_session, email, org):
        return {}
    org_config = (await db_session.execute(
        select(OrganizationConfig).where(OrganizationConfig.org_id == org.id)
    )).scalars().first()
    branding = resolve_org_email_branding(org, org_config, request)
    return {"lang": branding.lang, "org_name": branding.org_name}


def generate_verification_token() -> str:
    """Generate a secure verification token."""
    return secrets.token_urlsafe(32)


async def send_verification_email(
    request: Request,
    db_session: AsyncSession,
    user: User,
    org_id: int | None = None,
    next_path: str | None = None,
) -> str:
    """
    Generate a verification token, store in Redis, and send verification email.
    ``next_path`` (validated) is kept with the token so verifying lands there.

    Args:
        request: FastAPI request
        db_session: Database session
        user: User to send verification email to
        org_id: Organization ID (None for platform signups without org)

    Returns:
        Success message
    """
    org = None
    org_read = None
    org_uuid = NO_ORG_UUID
    # Stays empty for org-less (platform) signups, so those keep the platform's
    # own From name and mark rather than borrowing some organization's.
    branding_kwargs: dict = {}

    if org_id is not None:
        statement = select(Organization).where(Organization.id == org_id)
        org = (await db_session.execute(statement)).scalars().first()

        if not org:
            raise HTTPException(
                status_code=400,
                detail="Organization not found",
            )

        # Org branding and the org's host are only for its own members; anyone
        # else gets the platform mail, so an org cannot mail arbitrary accounts
        # a link to a host it controls.
        from src.security.org_auth import get_user_org

        if await get_user_org(user.id, org.id, db_session) is None:
            # Someone the org invited still reads the email in the org's
            # language, under its name; the link stays the platform's.
            branding_kwargs = await invitee_email_branding(request, db_session, user.email, org)
            org = None
            org_id = None

    if org is not None:
        org_uuid = org.org_uuid
        org_read = OrganizationRead.model_validate(org)

        org_config_stmt = select(OrganizationConfig).where(OrganizationConfig.org_id == org.id)
        org_config = (await db_session.execute(org_config_stmt)).scalars().first()
        from src.services.email.branding import resolve_org_email_branding

        branding_kwargs = resolve_org_email_branding(org, org_config, request).as_kwargs()

    # Get Redis connection
    r = get_redis_connection()

    # Generate secure token
    token = generate_verification_token()

    # Create verification object
    verification_data = {
        "token": token,
        "user_uuid": user.user_uuid,
        "org_uuid": org_uuid,
        "email": user.email,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc).timestamp() + TOKEN_TTL_SECONDS),
    }
    safe_next = safe_next_path(next_path)
    if safe_next:
        verification_data["next"] = safe_next

    # Store in Redis with TTL
    redis_key = f"email_verification:{user.user_uuid}:org:{org_uuid}:token:{token}"
    r.setex(redis_key, TOKEN_TTL_SECONDS, json.dumps(verification_data))

    # Convert to Read model for email function
    user_read = UserRead.model_validate(user)

    # Resolve the base URL for the verification link.
    #
    # Org-based signups always use the request-derived URL (the org's own
    # host is what the user signed up on). Platform / org-less signups
    # (org_id is None) frequently arrive without a trusted Origin/Referer, in
    # which case the generic request fallback would land on the org app
    # (frontend_domain), not the platform. So for org-less signups prefer, in
    # order: a trusted request origin → the explicitly-configured platform URL
    # (LEARNHOUSE_PLATFORM_URL) → the existing fallback. The platform-URL step
    # only fires when the env var is set, so self-hosted deployments that don't
    # set it keep their current behavior.
    if org_id is None:
        # The origin check may look up DNS, which blocks: run it in a thread.
        base_url = await asyncio.to_thread(get_trusted_base_url_from_request, request)
        if not base_url:
            platform_url = os.environ.get("LEARNHOUSE_PLATFORM_URL")
            base_url = (
                platform_url.rstrip("/")
                if platform_url
                else await asyncio.to_thread(get_base_url_from_request, request)
            )
    else:
        # Org signup: use the org-aware base URL so the verification link points at
        # the org's own host, including a verified CUSTOM DOMAIN (learn.acme.org),
        # not a generic host the request-derived URL would pick. Mirrors invites.
        from src.services.email.utils import get_org_signup_base_url
        base_url = await get_org_signup_base_url(
            org.slug, request, db_session=db_session, org_id=org_id
        )

    # Send verification email
    email_sent = send_email_verification_email(
        token=token,
        user=user_read,
        organization=org_read,
        email=user.email,
        base_url=base_url,
        **branding_kwargs,
    )

    if not email_sent:
        raise HTTPException(
            status_code=500,
            detail="Failed to send verification email",
        )

    return "Verification email sent"


async def verify_email_token(
    request: Request,
    db_session: AsyncSession,
    token: str,
    user_uuid: str,
    org_uuid: str,
) -> tuple[User, str]:
    """
    Verify an email verification token and mark email as verified.

    Args:
        request: FastAPI request
        db_session: Database session
        token: Verification token
        user_uuid: User UUID
        org_uuid: Organization UUID (or "none" for platform signups)

    Returns:
        Tuple of (verified user, success message). The user is returned so the
        caller can issue an authenticated session (auto sign-in) on success.
    """
    # Get Redis connection
    r = get_redis_connection()

    # Look up token in Redis
    redis_key = f"email_verification:{user_uuid}:org:{org_uuid}:token:{token}"
    token_data = r.get(redis_key)

    if not token_data:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired verification token",
        )

    # Parse token data
    verification_data = json.loads(token_data)

    # Check if token has expired
    if verification_data["expires_at"] < datetime.now(timezone.utc).timestamp():
        r.delete(redis_key)
        raise HTTPException(
            status_code=400,
            detail="Verification token has expired",
        )

    # Verify user UUID matches
    if verification_data["user_uuid"] != user_uuid:
        raise HTTPException(
            status_code=400,
            detail="Invalid verification token",
        )

    # Get user from database
    statement = select(User).where(User.user_uuid == user_uuid)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="User not found",
        )

    # A token only proves control of the address it was mailed to. If the
    # account's email has changed since, it must not verify the new one.
    if _normalize_email(verification_data.get("email")) != _normalize_email(user.email):
        r.delete(redis_key)
        raise HTTPException(
            status_code=400,
            detail="Invalid verification token",
        )

    # Check if already verified
    from src.services.users.users import inbox_unproven

    if user.email_verified:
        r.delete(redis_key)
        if inbox_unproven(user):
            # A self-hosted or admin-provisioned account marked verified
            # without proof: this mailed token is the proof. Whoever set the
            # password never proved the inbox, so it goes (and the sessions it
            # opened), like on a first Google or magic-link sign-in; the owner
            # sets a new one. SSO links made before go too.
            from src.services.auth.utils import claim_account_on_inbox_proof

            had_password = bool(user.password)
            await claim_account_on_inbox_proof(user, db_session)
            await _apply_invitations(request, db_session, user)
            return user, (INBOX_CLAIMED if had_password else "Email verified")
        return user, "Email already verified"

    claimed_password = False
    if inbox_unproven(user) or (user.password and await _invitations_waiting(db_session, user.email)):
        # Verifying applies the invitations waiting for the address (their
        # roles), and whoever set the password may not own the inbox (it was
        # set before this proof: at signup, or the email was changed to this
        # address since). So the password goes, with its sessions, before the
        # invitations apply, as on a self-hosted proof; the owner sets a new
        # one. Decided now, so an invitation sent after the signup counts too.
        from src.services.auth.utils import claim_account_on_inbox_proof

        claimed_password = bool(user.password)
        await claim_account_on_inbox_proof(user, db_session)
    else:
        # Identity-provider links made while the address was unproven go first.
        await _drop_unverified_sso_links(user.id, db_session)

        # Mark email as verified
        user.email_verified = True
        user.email_verified_at = datetime.now(timezone.utc).isoformat()

        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

    # Delete used token
    r.delete(redis_key)

    # Grants held for this address until it was proven (EE: CRM rules).
    from src.core.ee_hooks import notify_ee_email_verified

    notify_ee_email_verified(user.id)

    # Invitations addressed to the now-proven inbox apply.
    await _apply_invitations(request, db_session, user)

    # Dispatch webhook; resolve org_id from org_uuid
    if org_uuid != NO_ORG_UUID:
        org_statement = select(Organization).where(Organization.org_uuid == org_uuid)
        org = (await db_session.execute(org_statement)).scalars().first()
        if org:
            await dispatch_webhooks(
                event_name="user_email_verified",
                org_id=org.id,
                data={
                    "user_uuid": user.user_uuid,
                    "email": user.email,
                },
            )

    return user, (INBOX_CLAIMED if claimed_password else "Email verified successfully")


async def _invitations_waiting(db_session: AsyncSession, email: str) -> bool:
    """A pending invitation for this address in any org, database or Redis."""
    from src.services.onboarding.invites import _db_pending, _pending_records

    return bool(await _db_pending(db_session, email)) or bool(_pending_records(email))


async def _drop_unverified_sso_links(user_id: int, db_session: AsyncSession) -> None:
    from src.services.auth.utils import _drop_unverified_sso_links as drop

    await drop(user_id, db_session)


async def _apply_invitations(request: Request, db_session: AsyncSession, user: User) -> None:
    """Accept every invitation waiting for the address (never raises)."""
    from src.services.onboarding.invites import apply_all_pending_invites

    await apply_all_pending_invites(request, db_session, user, via="email_verified")


async def resend_verification_email(
    request: Request,
    db_session: AsyncSession,
    email: EmailStr,
    org_id: int | None = None,
    next_path: str | None = None,
) -> str:
    """
    Resend verification email with rate limiting.

    Args:
        request: FastAPI request
        db_session: Database session
        email: User email
        org_id: Organization ID (None for platform signups without org)

    Returns:
        Success message
    """
    # Check rate limit
    is_allowed, retry_after = check_verification_resend_rate_limit(email)

    if not is_allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many verification email requests. Please try again in {retry_after // 60} minutes.",
        )

    # SECURITY: return the same generic response on every path so the
    # endpoint cannot be used to enumerate accounts or to detect which
    # accounts are already verified. We still only send email when the
    # user exists and its inbox isn't proven yet.
    GENERIC_RESPONSE = (
        "If an account with this email exists, a verification email has been sent"
    )

    statement = select(User).where(User.email == email)
    user = (await db_session.execute(statement)).scalars().first()

    from src.services.users.users import inbox_proven

    # Also a self-hosted account still waiting for its first proof.
    if user and not inbox_proven(user):
        await send_verification_email(request, db_session, user, org_id, next_path=next_path)

    return GENERIC_RESPONSE


def invalidate_verification_tokens(user_uuid: str, org_uuid: str | None = None) -> None:
    """
    Invalidate all verification tokens for a user.
    Called when user changes email or for security reasons.

    Args:
        user_uuid: User UUID
        org_uuid: Organization UUID; None clears the user's tokens for every org
    """
    r = get_redis_connection()

    # Find and delete all tokens for this user/org (use scan_iter to avoid blocking Redis)
    pattern = f"email_verification:{user_uuid}:org:{org_uuid or '*'}:token:*"
    keys = list(r.scan_iter(match=pattern, count=100))

    if keys:
        r.delete(*keys)
