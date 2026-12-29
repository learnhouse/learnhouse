import asyncio
import json
import logging
import os
from src.services.audit.org_log import audit_account_event
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4
from fastapi import HTTPException, Request, UploadFile, status
import redis
from sqlmodel import select, func
from sqlmodel.ext.asyncio.session import AsyncSession
from config.config import get_learnhouse_config
from src.security.backoffice import is_user_backoffice_staff
from src.security.features_utils.usage import (
    check_limits_with_usage,
    increase_feature_usage,
)
from src.core.deployment_mode import get_deployment_mode
from src.services.users.email_check import ensure_real_email
from src.services.users.emails import (
    send_account_creation_email,
)
from src.services.orgs.invites import get_invite_code
from src.services.orgs.signup_answers import save_answers
from src.services.users.avatars import upload_avatar
from src.db.roles import Role, RoleRead
from src.security.rbac.rbac import (
    authorization_verify_based_on_roles_and_authorship,
    authorization_verify_if_user_is_anon,
)
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization, OrganizationRead
from src.db.users import (
    AnonymousUser,
    PublicUser,
    User,
    UserCreate,
    UserRead,
    UserReadPublic,
    UserRoleWithOrg,
    UserSession,
    UserUpdate,
    UserUpdatePassword,
)
from src.db.user_organizations import UserOrganization
from src.security.rbac.constants import ADMIN_OR_MAINTAINER_ROLE_IDS, ADMIN_ROLE_ID
from src.security.impersonation import is_shadow_email
from src.security.security import security_hash_password, security_verify_password
from src.services.security.password_validation import validate_password_complexity
from src.services.security.profile_validation import validate_profile_fields
from src.services.analytics.analytics import track
from src.services.analytics import events as analytics_events
from src.services.webhooks.dispatch import dispatch_webhooks
from src.core.ee_hooks import notify_ee_user_changed, notify_ee_user_deleting


def _session_epoch_now() -> datetime:
    """Value for ``password_changed_at`` that invalidates every earlier session.

    Whole seconds: a session minted right after carries an integer ``iat`` and
    must not count as issued before the stamp.
    """
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


# Self-hosted signups are marked verified without an email round trip. An
# empty ``email_verified_at`` records that nothing has proven the signer
# controls the inbox yet: the first Google or magic-link sign-in, or a password
# reset, stamps it and drops any password set before then. Older rows hold NULL
# or a timestamp, never an empty string, so they are unaffected.
_INBOX_UNPROVEN = ""


def inbox_unproven(user) -> bool:
    return user.email_verified_at == _INBOX_UNPROVEN


def inbox_proven(user) -> bool:
    """Whether the account's owner has shown they control its inbox: verified,
    and not a self-hosted signup still waiting for its first proof. Invitations
    addressed to the email go only to such an account (or through the emailed
    personal link, which is itself the proof)."""
    return bool(getattr(user, "email_verified", False)) and getattr(user, "email_verified_at", None) != _INBOX_UNPROVEN


async def _unverified_marker(db_session: AsyncSession, user_object: UserCreate) -> str | None:
    """``email_verified_at`` for a new unverified (SaaS) account. When the
    address has an invitation waiting, whoever signs up with it may not own
    the inbox, yet verifying would hand the invitation (its role) to this
    account: the password is marked as set before the proof, so verifying
    drops it and the owner sets their own (``claim_account_on_inbox_proof``).
    Other signups keep their password as before."""
    if not user_object.password:
        return None
    from src.services.onboarding.invites import _db_pending, _pending_records

    if await _db_pending(db_session, user_object.email) or _pending_records(user_object.email):
        return _INBOX_UNPROVEN
    return None


def clear_inbox_unproven(user) -> None:
    """Record that something (Google, an emailed link or reset code) proved the inbox."""
    if inbox_unproven(user):
        user.email_verified_at = datetime.now(timezone.utc).isoformat()


def _reject_urls_in_profile_fields(**fields) -> None:
    """Reject display-name fields containing URLs/links (S: phishing relay).

    Raises HTTP 400 ``PROFILE_FIELD_INVALID`` if any of ``username``,
    ``first_name`` or ``last_name`` contains a link. ``None`` values are
    skipped so this is safe for partial updates.
    """
    result = validate_profile_fields(fields)
    if not result.is_valid:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "PROFILE_FIELD_INVALID",
                "message": "Display name fields may not contain URLs or links",
                "errors": result.errors,
                "invalid_fields": result.invalid_fields,
            },
        )


async def _resolve_signup_custom_fields(
    user_object: UserCreate,
    org_id: int,
    db_session: AsyncSession,
    enforce_required: bool = True,
) -> dict | None:
    """The answers to store for a public signup to this org.

    Only keys the org declared as signup fields survive; the submitted
    ``extra_metadata`` blob is ignored entirely. Returns ``None`` when there is
    nothing to store.

    Also refuses a signup without a first and last name when the org asks for
    a full name.

    ``enforce_required`` is False for OAuth, which has no form to fill in.
    """
    from src.services.orgs.signup_fields import (
        get_signup_fields,
        has_full_name,
        requires_full_name,
        validate_signup_field_values,
    )

    org_config = await _get_org_config_for_signup(org_id, db_session)
    if (
        enforce_required
        and requires_full_name(org_config)
        and not has_full_name(user_object.first_name, user_object.last_name)
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "FULL_NAME_REQUIRED",
                "message": "Enter your first and last name.",
            },
        )
    fields = get_signup_fields(org_config)
    if not fields:
        return None

    values = validate_signup_field_values(
        fields, user_object.custom_fields, enforce_required=enforce_required
    )
    return values or None


async def _get_org_config_for_signup(
    org_id: int, db_session: AsyncSession
) -> dict | None:
    from src.db.organization_config import OrganizationConfig

    statement = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
    org_config = (await db_session.execute(statement)).scalars().first()
    return org_config.config if org_config else None


async def _get_welcome_cta_url(
    request: Request,
    db_session: AsyncSession,
    org_id: int | None,
) -> str | None:
    """Where the welcome email's "Get Started" button should land.

    - Account created inside an org → that org's own home, on the org's host
      (verified custom domain when it has one). Mirrors the verification and
      invite emails so the user stays on the host their session lives on.
    - Org-less signup → the platform's organizations list, so the user picks
      or creates an org rather than landing somewhere with no org context.

    Returns None if no URL can be resolved, letting the caller fall back.
    """
    from src.services.email.utils import (
        get_base_url_from_request,
        get_org_signup_base_url,
        get_trusted_base_url_from_request,
    )

    try:
        if org_id is not None:
            org_stmt = select(Organization).where(Organization.id == org_id)
            org = (await db_session.execute(org_stmt)).scalars().first()
            if org is not None:
                base_url = await get_org_signup_base_url(
                    org.slug, request, db_session=db_session, org_id=org_id
                )
                # The org's own landing page, NOT `/home`: `/home` is the
                # platform org picker on every host, so an org-scoped
                # `{org-host}/home` bounces the user to "Your Organizations"
                # instead of the academy the email is about.
                return base_url.rstrip("/") or "/"
            return None

        # Org-less signups often arrive without a trusted Origin/Referer, and the
        # generic request fallback would land on the org app rather than the
        # platform, so only use it after the explicit platform URL.
        # The origin check may look up DNS, which blocks: run it in a thread.
        base_url = await asyncio.to_thread(get_trusted_base_url_from_request, request)
        if not base_url:
            platform_url = os.environ.get("LEARNHOUSE_PLATFORM_URL")
            base_url = (
                platform_url.rstrip("/")
                if platform_url
                else await asyncio.to_thread(get_base_url_from_request, request)
            )
        return f"{base_url.rstrip('/')}/organizations"
    except Exception:
        # A welcome email with a fallback link beats no welcome email.
        logging.getLogger(__name__).warning(
            "Could not resolve welcome email CTA URL", exc_info=True
        )
        return None


# How a signup joined the org, for analytics: an invite code ("invite") or a
# personal invitation link ("invite_link").
_JOIN_METHODS = {"invite": "invite_code", "invite_link": "invite_link"}


async def create_user(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    user_object: UserCreate,
    org_id: int,
    is_oauth: bool = False,
    signup_provider: str = "email",
    email_verified_by_link: bool = False,
    next_path: str | None = None,
    keep_invitations: bool = False,
):
    # ``keep_invitations``: the caller accepts the address's pending invitation
    # right after (an emailed link, Google); otherwise joining here closes it.
    # ``email_verified_by_link``: the account comes from a personal invitation
    # link mailed to this address, so the inbox is already proven; it starts
    # verified and gets the welcome email instead of a verification one.
    # Validate password complexity (skip for OAuth users who have empty passwords)
    if user_object.password and not is_oauth:
        validation_result = validate_password_complexity(user_object.password)
        if not validation_result.is_valid:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "WEAK_PASSWORD",
                    "message": "Password does not meet security requirements",
                    "errors": validation_result.errors,
                    "requirements": validation_result.requirements,
                },
            )

    # Fake email domains (throwaway, non-existent, no mail server) can't sign
    # up. Google accounts and emailed invitation links already proved the inbox.
    if not is_oauth and not email_verified_by_link:
        await ensure_real_email(str(user_object.email))

    # Reject phishing links in display-name fields at signup.
    _reject_urls_in_profile_fields(
        username=user_object.username,
        first_name=user_object.first_name,
        last_name=user_object.last_name,
    )

    user = User.model_validate(user_object)

    # RBAC check
    await rbac_check(request, current_user, "create", "user_x", db_session)

    # Complete the user object
    user.user_uuid = f"user_{uuid4()}"
    user.password = security_hash_password(user_object.password) if user_object.password else ""

    # OAuth users, invitation-link signups and OSS mode get auto-verified
    # email. A self-hosted email signup never proved the inbox, so it is
    # marked unproven until it does; an emailed invitation link proves it.
    if is_oauth or email_verified_by_link or get_deployment_mode() != 'saas':
        user.email_verified = True
        user.email_verified_at = (
            datetime.now(timezone.utc).isoformat() if (is_oauth or email_verified_by_link)
            else _INBOX_UNPROVEN
        )
        user.signup_method = signup_provider if is_oauth else "email"
    else:
        user.email_verified = False
        user.email_verified_at = await _unverified_marker(db_session, user_object)
        user.signup_method = "email"

    user.creation_date = str(datetime.now())
    user.update_date = str(datetime.now())
    # Sessions are keyed by email, so a token left over from an earlier
    # account with this address must not attach to the new one.
    user.password_changed_at = _session_epoch_now()

    # Verifications

    # Check if Organization exists
    statement = select(Organization).where(Organization.id == org_id)
    result = (await db_session.execute(statement)).scalars().first()

    if not result:
        raise HTTPException(
            status_code=400,
            detail="Organization does not exist",
        )

    # SECURITY: signup is public, so the submitted extra_metadata blob is never
    # trusted: discard it. The answers to store come from the org's declared
    # signup fields alone. Raises 400 when a required field is missing or
    # invalid.
    #
    # OAuth never sees the signup form, so required fields cannot be enforced
    # here; that would make an org with a required field unable to use Google
    # sign-in at all. Those users are asked to complete their profile after
    # landing instead (see the signup-fields completion endpoint).
    user.extra_metadata = None
    signup_answers = await _resolve_signup_custom_fields(
        user_object, org_id, db_session, enforce_required=not is_oauth
    )

    # Usage check
    await check_limits_with_usage("members", org_id, db_session)

    # SECURITY: single generic error for both email and username conflicts so
    # the endpoint cannot be used to probe which addresses or handles are
    # already registered (account enumeration).
    conflict = (await db_session.execute(
        select(User).where(
            (User.username == user.username)
            | (func.lower(User.email) == str(user.email).lower())
        )
    )).scalars().first()

    if conflict:
        raise HTTPException(
            status_code=400,
            detail="Email or username is already in use",
        )

    # Exclude unset values; strip protected fields to prevent privilege escalation.
    # `extra_metadata` is protected here because it was just discarded;
    # re-applying the submitted value would let a public caller store arbitrary
    # JSON.
    _PROTECTED_FIELDS = {"is_backoffice_staff", "id", "user_uuid", "extra_metadata"}
    user_data = user.model_dump(exclude_unset=True)
    for key, value in user_data.items():
        if key not in _PROTECTED_FIELDS:
            setattr(user, key, value)

    # Add user to database
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    # Link user and organization
    user_organization = UserOrganization(
        user_id=user.id if user.id else 0,
        org_id=org_id,
        role_id=4,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    db_session.add(user_organization)
    if signup_answers:
        await save_answers(org_id, user_organization.user_id, signup_answers, db_session)
    await db_session.commit()
    await db_session.refresh(user_organization)

    user_read = UserRead.model_validate(user)

    if not keep_invitations and inbox_proven(user):
        # The inbox is proven (an emailed link): the invitations waiting for
        # the address apply now, this org's on the membership just made.
        from src.services.onboarding.invites import apply_all_pending_invites

        await apply_all_pending_invites(request, db_session, user, via="signup", joined_org_id=org_id)

    await increase_feature_usage("members", org_id, db_session)

    # Brand-new signups skip notify_user_joined_org (they get the welcome
    # email instead), so tell the org's admins here.
    from src.services.feature_notifications import notify_member_joined

    await notify_member_joined(db_session, org_id, user)

    # Track user signup
    await track(
        event_name=analytics_events.USER_SIGNED_UP,
        org_id=org_id,
        user_id=user.id if user.id else 0,
        properties={"signup_method": signup_provider},
    )
    await track(
        event_name=analytics_events.USER_JOINED_ORG,
        org_id=org_id,
        user_id=user.id if user.id else 0,
        properties={"join_method": _JOIN_METHODS.get(signup_provider, "signup")},
    )
    await dispatch_webhooks(
        event_name=analytics_events.USER_SIGNED_UP,
        org_id=org_id,
        data={
            "user": {
                "user_uuid": user.user_uuid,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
            },
            "signup_method": signup_provider,
        },
    )

    # Send verification email for non-OAuth users, account creation email for
    # OAuth users and invitation-link signups (both arrive with a proven inbox)
    if is_oauth or email_verified_by_link:
        org_config_stmt = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
        org_config = (await db_session.execute(org_config_stmt)).scalars().first()
        # White-label the welcome email to the org: name it in the subject/body,
        # its logo/color/From name, in its language.
        from src.services.email.branding import resolve_org_email_branding
        org_stmt = select(Organization).where(Organization.id == org_id)
        org = (await db_session.execute(org_stmt)).scalars().first()
        send_account_creation_email(
            user=user_read,
            email=user_read.email,
            cta_url=await _get_welcome_cta_url(request, db_session, org_id),
            org_name=org.name if org else None,
            **resolve_org_email_branding(org, org_config, request).as_kwargs(),
        )
    elif get_deployment_mode() == 'saas':
        # Import here to avoid circular imports
        from src.services.users.email_verification import send_verification_email
        await send_verification_email(request, db_session, user, org_id, next_path=next_path)

    # Answers the org maps to people data (department, manager...) land on
    # the member's profile too (EE; never fails the signup). Last, so nothing
    # after it reads the user row.
    if signup_answers:
        from src.core.ee_hooks import sync_ee_signup_answers

        await sync_ee_signup_answers(org_id, user_read.id, db_session, actor=user_read, request=request)

    return user_read


async def create_user_with_invite(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    user_object: UserCreate,
    org_id: int,
    invite_code: str,
    next_path: str | None = None,
):

    # Check if invite code exists
    inviteCode = await get_invite_code(
        request, org_id, invite_code, current_user, db_session
    )

    if not inviteCode:
        raise HTTPException(
            status_code=400,
            detail="Invite code is incorrect",
        )

    # Usage check
    await check_limits_with_usage("members", org_id, db_session)

    # Count the code's use before the account and membership exist (it rides
    # their first commit): a capped code never lets one more person in.
    from src.services.orgs.invitations.apply import apply_invite_code, claim_code_for_join

    claimed = await claim_code_for_join(db_session, inviteCode)

    user = await create_user(request, db_session, current_user, user_object, org_id, signup_provider="invite", next_path=next_path)

    # Apply the code's settings: its role, user groups and courses (a Redis
    # code: its user group).
    org_row = await db_session.get(Organization, org_id)
    if org_row is not None:
        await apply_invite_code(request, db_session, user, org_row, inviteCode, claimed=claimed)

    # NOTE: members usage is already incremented inside create_user(); do not
    # increment again here or every invited signup double-counts the member quota.

    # Mark the invitation as no longer pending in Redis
    try:
        LH_CONFIG = get_learnhouse_config()
        redis_conn_string = LH_CONFIG.redis_config.redis_connection_string
        if redis_conn_string:
            r = redis.Redis.from_url(redis_conn_string)
            statement = select(Organization).where(Organization.id == org_id)
            org = (await db_session.execute(statement)).scalars().first()
            if org:
                # Invites are keyed on the lower-cased address; without
                # normalising here a signup that typed the address with
                # different capitals left the invitation showing as "Pending"
                # forever even though the person had joined.
                redis_key = (
                    f"invited_user:{user_object.email.strip().lower()}"
                    f":org:{org.org_uuid}"
                )
                invited_data = r.get(redis_key)
                if invited_data:
                    invited_record = json.loads(invited_data)
                    invited_record["pending"] = False
                    remaining_ttl = r.ttl(redis_key)
                    r.set(
                        redis_key,
                        json.dumps(invited_record),
                        ex=remaining_ttl if remaining_ttl > 0 else None,
                    )
    except Exception:
        logging.getLogger(__name__).warning(
            "Failed to update invitation pending status for %s",
            user_object.email,
        )

    return user


async def create_user_without_org(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    user_object: UserCreate,
    is_oauth: bool = False,
    signup_provider: str = "email",
    next_path: str | None = None,
    invited_org_id: int | None = None,
):
    # ``invited_org_id``: signing up to join this org through an invitation
    # that applies once the email is verified. Its signup fields are kept.
    # The verification email is the platform's (the org's host is only for
    # members); ``next_path`` brings the person back to the invitation.
    # Validate password complexity (skip for OAuth users who have empty passwords)
    if user_object.password and not is_oauth:
        validation_result = validate_password_complexity(user_object.password)
        if not validation_result.is_valid:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "WEAK_PASSWORD",
                    "message": "Password does not meet security requirements",
                    "errors": validation_result.errors,
                    "requirements": validation_result.requirements,
                },
            )

    # Fake email domains (throwaway, non-existent, no mail server) can't sign
    # up. Google accounts already proved the inbox; an invited address was
    # chosen by the org's admin.
    if not is_oauth and invited_org_id is None:
        await ensure_real_email(str(user_object.email))

    # Reject phishing links in display-name fields at signup.
    _reject_urls_in_profile_fields(
        username=user_object.username,
        first_name=user_object.first_name,
        last_name=user_object.last_name,
    )

    user = User.model_validate(user_object)

    # RBAC check
    await rbac_check(request, current_user, "create", "user_x", db_session)

    # Complete the user object
    user.user_uuid = f"user_{uuid4()}"
    user.password = security_hash_password(user_object.password) if user_object.password else ""

    # OAuth users and OSS mode get auto-verified email. A self-hosted email
    # signup never proved the inbox, so it is marked unproven until it does.
    if is_oauth or get_deployment_mode() != 'saas':
        user.email_verified = True
        user.email_verified_at = (
            datetime.now(timezone.utc).isoformat() if is_oauth else _INBOX_UNPROVEN
        )
        user.signup_method = signup_provider if is_oauth else "email"
    else:
        user.email_verified = False
        user.email_verified_at = await _unverified_marker(db_session, user_object)
        user.signup_method = "email"

    user.creation_date = str(datetime.now())
    user.update_date = str(datetime.now())
    # Sessions are keyed by email, so a token left over from an earlier
    # account with this address must not attach to the new one.
    user.password_changed_at = _session_epoch_now()

    # SECURITY: this endpoint is public and has no org, so there are no declared
    # signup fields to validate against, so nothing may be stored. Dropping the
    # submitted blob stops an anonymous caller writing arbitrary JSON. Joining
    # an org through an invitation: only the answers to that org's declared
    # fields are kept, for it to read once the invitation is accepted.
    user.extra_metadata = None
    signup_answers = (
        await _resolve_signup_custom_fields(user_object, invited_org_id, db_session)
        if invited_org_id is not None
        else None
    )

    # Verifications

    # SECURITY: single generic error for both email and username conflicts to
    # prevent account enumeration via this org-less signup endpoint.
    conflict = (await db_session.execute(
        select(User).where(
            (User.username == user.username)
            | (func.lower(User.email) == str(user.email).lower())
        )
    )).scalars().first()

    if conflict:
        raise HTTPException(
            status_code=400,
            detail="Email or username is already in use",
        )

    # Exclude unset values; strip protected fields to prevent privilege escalation.
    # `extra_metadata` is protected because this org-less path has no declared
    # signup fields, so a submitted blob must never reach the database.
    _PROTECTED_FIELDS = {"is_backoffice_staff", "id", "user_uuid", "extra_metadata"}
    user_data = user.model_dump(exclude_unset=True)
    for key, value in user_data.items():
        if key not in _PROTECTED_FIELDS:
            setattr(user, key, value)

    # Add user to database
    db_session.add(user)
    if invited_org_id is not None and signup_answers:
        await db_session.flush()  # the answers need the account's id
        await save_answers(invited_org_id, user.id or 0, signup_answers, db_session)
    await db_session.commit()
    await db_session.refresh(user)

    user_read = UserRead.model_validate(user)

    # OAuth users get welcome email (already verified)
    # Non-OAuth SaaS users get verification email (no org needed)
    if is_oauth or get_deployment_mode() != 'saas':
        send_account_creation_email(
            user=user_read,
            email=user_read.email,
            cta_url=await _get_welcome_cta_url(request, db_session, org_id=None),
        )
        if invited_org_id is not None and inbox_unproven(user):
            # Marked verified without a round trip, but the invitation waits
            # for a proven inbox: send the proof request. Never fails the signup.
            from src.services.users.email_verification import send_verification_email

            try:
                await send_verification_email(request, db_session, user, invited_org_id, next_path=next_path)
            except Exception:
                logging.getLogger(__name__).warning(
                    "Could not send the verification email for user %s", user.id, exc_info=True
                )
    else:
        from src.services.users.email_verification import send_verification_email
        await send_verification_email(request, db_session, user, org_id=invited_org_id, next_path=next_path)

    return user_read


async def update_user(
    request: Request,
    db_session: AsyncSession,
    user_id: int,
    current_user: PublicUser | AnonymousUser,
    user_object: UserUpdate,
):
    # Get user
    statement = select(User).where(User.id == user_id)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="User does not exist",
        )

    # RBAC check
    await rbac_check(request, current_user, "update", user.user_uuid, db_session)

    is_owner = current_user.id == user.id
    acting_backoffice = not is_owner and await is_user_backoffice_staff(current_user.id, db_session)

    # Email and username identify a global account; only its owner (or a
    # backoffice) changes them, never an admin of one of its orgs.
    # EmailStr lowercases the domain, so a form that re-sends the stored
    # address can differ from it in case alone; that is not a change.
    email_changed = (user_object.email or "").strip().lower() != (user.email or "").strip().lower()
    identity_changed = email_changed or user_object.username != user.username
    if identity_changed and not is_owner and not acting_backoffice:
        raise HTTPException(
            status_code=403,
            detail="Only the account owner can change its email or username",
        )

    if not is_owner and not acting_backoffice:
        await _check_org_admin_can_edit_account(user, db_session)

    if email_changed and is_owner:
        # A real account can't move to a throwaway address either.
        await ensure_real_email(str(user_object.email))

    if email_changed:
        actor = user if is_owner else (await db_session.execute(
            select(User).where(User.id == current_user.id)
        )).scalars().first()
        await _require_reauth_for_email_change(actor, user_object, db_session)

    # Reject phishing links in display-name fields on profile update.
    _reject_urls_in_profile_fields(
        username=user_object.username,
        first_name=user_object.first_name,
        last_name=user_object.last_name,
    )

    # Verifications

    # SECURITY: merge email/username conflict errors into one generic message
    # so an authenticated attacker cannot iterate candidate usernames/emails
    # via the update endpoint to enumerate other accounts.
    conflict = (await db_session.execute(
        select(User).where(
            (
                (User.username == user_object.username)
                | (func.lower(User.email) == str(user_object.email).lower())
            )
            & (User.id != user.id)
        )
    )).scalars().first()

    if conflict:
        raise HTTPException(
            status_code=400,
            detail="Email or username is already in use",
        )

    # Update user; strip protected fields to prevent privilege escalation.
    # email_verified is also protected so changing the email cannot leave
    # the account appearing "already verified" on the new address.
    # extra_metadata is protected because it holds the answers to the org's
    # signup fields: letting a member rewrite it through their own profile
    # would let them forge data the organization collected about them.
    _PROTECTED_FIELDS = {
        "is_backoffice_staff",
        "id",
        "user_uuid",
        "email_verified",
        "email_verified_at",
        "extra_metadata",
    }
    user_data = user_object.model_dump(
        exclude_unset=True, exclude={"current_password", "mfa_code"}
    )
    if not email_changed:
        # Keep the stored spelling; login matches the address exactly.
        user_data.pop("email", None)

    # SECURITY: if the email actually changed, force re-verification on the
    # new address. SaaS login requires email_verified=True, so this prevents
    # a compromised session from pivoting to an attacker-controlled address
    # while keeping the trusted-since-signup flag set.
    previous_email = user.email
    if email_changed:
        user.email_verified = False
        user.email_verified_at = None
        # Sessions are keyed by email: end every session minted before the
        # change, including any token still around for the new address from
        # an account that held it before. The web app signs the user out after
        # an email change, so they come back through a fresh sign-in.
        user.password_changed_at = _session_epoch_now()

    for key, value in user_data.items():
        if key not in _PROTECTED_FIELDS:
            setattr(user, key, value)

    user.update_date = str(datetime.now())

    # Update user in database
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    if email_changed:
        await _after_email_change(request, db_session, user, previous_email)
        audit_account_event(
            request, "security.email.changed", user,
            actor=current_user,
            changes={"email": {"from": previous_email, "to": user.email}},
            details={"sessions_revoked": True},
        )

    # Connected CRMs (EE) update the member's contact.
    notify_ee_user_changed(user.id)

    user = UserRead.model_validate(user)

    return user


async def _check_org_admin_can_edit_account(user: User, db_session: AsyncSession) -> None:
    """Refuse an org admin's edit of a global account their org does not solely own.

    The ``User`` row is shared by every org it belongs to, so (as for API
    tokens) an org admin may only rewrite it when the account is an ordinary
    member of that one org: never a backoffice staff member, an Admin/Maintainer, or an
    account that also belongs to another organization.
    """
    if user.is_backoffice_staff:
        raise HTTPException(status_code=403, detail="You cannot modify backoffice accounts")
    memberships = (await db_session.execute(
        select(UserOrganization).where(UserOrganization.user_id == user.id)
    )).scalars().all()
    if len(memberships) != 1:
        raise HTTPException(
            status_code=403,
            detail="You cannot modify accounts that belong to other organizations",
        )
    if memberships[0].role_id in ADMIN_OR_MAINTAINER_ROLE_IDS:
        raise HTTPException(
            status_code=403,
            detail="You cannot modify Admin or Maintainer accounts",
        )


async def _require_reauth_for_email_change(
    actor: User | None, user_object: UserUpdate, db_session: AsyncSession
) -> None:
    """Moving an account to another inbox hands over password resets and
    magic links, so a session alone is not enough: prove the password, or a
    second factor for accounts that have no password."""
    if actor is None:
        raise HTTPException(status_code=403, detail="Re-authentication required")

    if actor.password:
        try:
            valid = bool(user_object.current_password) and security_verify_password(
                user_object.current_password, actor.password
            )
        except Exception:
            valid = False
        if not valid:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "INVALID_PASSWORD",
                    "message": "Enter your current password to change your email.",
                },
            )
        return

    from src.services.auth.mfa import decrypt_secret, get_user_mfa, verify_and_consume_totp

    mfa = await get_user_mfa(db_session, actor.id)
    if mfa is not None and mfa.confirmed_at is not None:
        secret = decrypt_secret(mfa.secret_encrypted)
        if not (
            secret is not None
            and user_object.mfa_code
            and await verify_and_consume_totp(
                db_session, actor.id, secret, user_object.mfa_code, mfa.last_used_timestep
            )
        ):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "INVALID_MFA_CODE",
                    "message": "Enter a valid two-factor code to change your email.",
                },
            )
        return

    # No password and no second factor (e.g. a Google-only account): nothing
    # beyond the session proves who is asking. Setting a password through the
    # reset flow proves control of the current inbox and unlocks the change.
    raise HTTPException(
        status_code=403,
        detail={
            "code": "PASSWORD_REQUIRED",
            "message": "Set a password first (use \"Forgot password\" on the sign-in page), then change your email.",
        },
    )


async def _after_email_change(
    request: Request, db_session: AsyncSession, user: User, previous_email: str
) -> None:
    """Kill verification links sent to the old address, ask the new one to
    verify, and warn the old one. Mail failures never undo the change."""
    from src.services.users.email_verification import (
        invalidate_verification_tokens,
        send_verification_email,
    )
    from src.services.users.emails import send_email_changed_notice

    try:
        invalidate_verification_tokens(user.user_uuid)
    except Exception:
        logging.warning("Could not invalidate verification tokens after email change")

    try:
        await send_verification_email(request, db_session, user, org_id=None)
    except Exception:
        logging.warning("Could not send verification email after email change")

    send_email_changed_notice(
        email=previous_email, new_email=user.email, username=user.username
    )


async def update_user_avatar(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    avatar_file: UploadFile | None = None,
):
    # Get user
    statement = select(User).where(User.id == current_user.id)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="User does not exist",
        )

    # RBAC check
    await rbac_check(request, current_user, "update", user.user_uuid, db_session)

    # Upload avatar with security validation
    if avatar_file and avatar_file.filename:
        try:
            name_in_disk = await upload_avatar(avatar_file, user.user_uuid)
            user.avatar_image = name_in_disk
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=f"Avatar upload failed: {str(e)}",
            )

    # Update user in database
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    user = UserRead.model_validate(user)

    return user


async def update_user_password(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    user_id: int,
    form: UserUpdatePassword,
):
    """
    Update user password.

    SECURITY: Users can only change their own password. This function:
    1. Validates that user_id matches current_user.id (IDOR protection)
    2. Verifies the old password before allowing change
    3. Validates password complexity requirements
    """

    # Users can ONLY change their own password
    if current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only change your own password",
        )

    # Validate new password complexity
    validation_result = validate_password_complexity(form.new_password)
    if not validation_result.is_valid:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "WEAK_PASSWORD",
                "message": "Password does not meet security requirements",
                "errors": validation_result.errors,
                "requirements": validation_result.requirements,
            },
        )

    # Get user (we already verified it's the current user)
    statement = select(User).where(User.id == user_id)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="User does not exist",
        )

    # Verify old password before allowing change. Accounts with no local
    # password (Google/SSO signups, admin-provisioned users) store an empty
    # sentinel that pwdlib rejects with UnknownHashError, which surfaced as a 500
    # instead of an answer. There is no old password to prove here, so refuse it
    # the same way a wrong one is refused.
    if not user.password or not security_verify_password(form.old_password, user.password):
        audit_account_event(request, "security.password.change_failed", user, outcome="failed", reason="wrong_password")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong password"
        )

    # Update user
    user.password = security_hash_password(form.new_password)
    # SECURITY: stamp the change so every token minted before it is rejected by
    # get_current_user and /auth/refresh. Without this, a session stolen before
    # the password change survives it for the full refresh-token lifetime; the
    # reset-code flow already stamps it, this one did not.
    user.password_changed_at = _session_epoch_now()
    user.update_date = str(datetime.now())

    # Update user in database
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    # Belt-and-braces: also push the Redis revocation cutoff so tokens without
    # an ``iat`` (pre-upgrade) die too. Never block the password change on it.
    if user.id is not None:
        try:
            # Imported here: src.security.auth imports this module, so a
            # top-level import would be circular.
            from src.security.auth import revoke_user_sessions_before

            revoke_user_sessions_before(user.id)
        except Exception:
            pass
        audit_account_event(request, "security.password.changed", user, details={"sessions_revoked": True})

    user = UserRead.model_validate(user)

    return user


async def _can_see_user(current_user, target: User, db_session: AsyncSession) -> bool:
    """Whether ``current_user`` may look ``target`` up by id/uuid/username.

    SECURITY: these lookups only require a login, and any account could
    otherwise walk the id space and read every user's profile on the platform.
    Visible: yourself, anyone you share an org with, or anyone if backoffice.
    An API token is scoped to its org, so it sees only that org's members.
    Callers answer 404 either way, so a miss does not confirm the account.
    """
    from src.db.users import APITokenUser

    if isinstance(current_user, AnonymousUser):
        return False

    if isinstance(current_user, APITokenUser):
        member = (await db_session.execute(
            select(UserOrganization.id).where(
                UserOrganization.user_id == target.id,
                UserOrganization.org_id == current_user.org_id,
            ).limit(1)
        )).first()
        return member is not None

    caller_id = current_user.id
    if caller_id == target.id:
        return True
    if await is_user_backoffice_staff(caller_id, db_session):
        return True

    caller_orgs = select(UserOrganization.org_id).where(
        UserOrganization.user_id == caller_id
    )
    shared = (await db_session.execute(
        select(UserOrganization.id).where(
            UserOrganization.user_id == target.id,
            UserOrganization.org_id.in_(caller_orgs),  # type: ignore[union-attr]
        ).limit(1)
    )).first()
    return shared is not None


async def read_user_by_id(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    user_id: int,
):
    """
    Get user by ID.

    SECURITY: Returns 404 with generic message to prevent user enumeration.
    Returns UserReadPublic to exclude sensitive fields (is_backoffice_staff, signup_method).
    """
    # Get user
    statement = select(User).where(User.id == user_id)
    user = (await db_session.execute(statement)).scalars().first()

    if not user or not await _can_see_user(current_user, user, db_session):
        raise HTTPException(
            status_code=404,
            detail="Resource not found",  # Generic message prevents enumeration
        )

    return UserReadPublic.model_validate(user)


async def read_user_by_uuid(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    user_uuid: str,
):
    """
    Get user by UUID.

    SECURITY: Returns 404 with generic message to prevent user enumeration.
    Returns UserReadPublic to exclude sensitive fields (is_backoffice_staff, signup_method).
    """
    # Get user
    statement = select(User).where(User.user_uuid == user_uuid)
    user = (await db_session.execute(statement)).scalars().first()

    if not user or not await _can_see_user(current_user, user, db_session):
        raise HTTPException(
            status_code=404,
            detail="Resource not found",  # Generic message prevents enumeration
        )

    return UserReadPublic.model_validate(user)


async def read_user_by_username(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    username: str,
):
    """
    Get user by username.

    SECURITY: Returns 404 with generic message to prevent username enumeration.
    Returns UserReadPublic to exclude sensitive fields (is_backoffice_staff, signup_method).
    """
    # Get user
    statement = select(User).where(User.username == username)
    user = (await db_session.execute(statement)).scalars().first()

    if not user or not await _can_see_user(current_user, user, db_session):
        raise HTTPException(
            status_code=404,
            detail="Resource not found",  # Generic message prevents enumeration
        )

    return UserReadPublic.model_validate(user)


async def get_user_session(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
) -> UserSession:
    # Get user
    statement = select(User).where(User.user_uuid == current_user.user_uuid)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="User does not exist",
        )

    user = UserRead.model_validate(user)

    # Get roles and orgs in a single JOIN query (avoids N+1); cap at 100 to prevent
    # unbounded result sets for users with many org memberships
    statement = (
        select(Role, Organization)
        .join(UserOrganization, UserOrganization.role_id == Role.id)
        .join(Organization, Organization.id == UserOrganization.org_id)
        .where(UserOrganization.user_id == user.id)
    )
    results = (await db_session.execute(statement.limit(100))).all()
    if len(results) == 100:  # pragma: no cover
        logging.getLogger(__name__).warning(
            "User %s has 100+ org memberships, result truncated", user.id
        )

    # org.email defaults to the creator's personal address; only the people
    # who can edit the org settings get it back. Same rights-based rule as the
    # org reads, so a custom role holding organizations.update sees it and a
    # role id alone never does.
    from src.services.orgs.orgs import _redact_emails_for_member

    org_reads = await _redact_emails_for_member(
        [OrganizationRead.model_validate(org) for _role, org in results],
        user.id,
        db_session,
    )
    roles = [
        UserRoleWithOrg(role=RoleRead.model_validate(role), org=org_read)
        for (role, _org), org_read in zip(results, org_reads)
    ]

    user_session = UserSession(
        user=user,
        roles=roles,
    )

    return user_session


async def authorize_user_action(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    resource_uuid: str,
    action: Literal["create", "read", "update", "delete"],
):
    # Get user
    statement = select(User).where(User.user_uuid == current_user.user_uuid)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="User does not exist",
        )

    # Same resource checker the content routes use: it scopes the answer to
    # the resource's own org and visibility. The legacy role/authorship helper
    # granted read on any group-less resource in any org, and its paywall
    # branch answered 402 with offer details, turning this into a cross-org
    # existence and pricing oracle.
    from src.security.rbac import AccessAction, check_resource_access

    decision = await check_resource_access(
        request,
        db_session,
        current_user,
        resource_uuid,
        AccessAction(action),
        raise_on_deny=False,
    )

    if decision.allowed:
        return True
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to perform this action",
        )


async def delete_user_by_id(
    request: Request,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser,
    user_id: int,
):
    # Get user
    statement = select(User).where(User.id == user_id)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        raise HTTPException(
            status_code=400,
            detail="User does not exist",
        )

    # RBAC check
    await rbac_check(request, current_user, "delete", user.user_uuid, db_session)

    # Deleting an account is global and cascades to every org the user is the
    # sole admin of. Org admins remove members from their org instead.
    if current_user.id != user.id and not await is_user_backoffice_staff(current_user.id, db_session):
        raise HTTPException(
            status_code=403,
            detail="Only the account owner can delete this account",
        )

    # Capture identity before deletion for the confirmation ('goodbye') email.
    deleted_email = user.email
    deleted_username = user.username

    from src.routers.users import _invalidate_session_cache

    # Delete organizations the user is the SOLE admin of, so we don't leave
    # behind orphaned, admin-less organizations when an account goes away.
    # An org is deleted only when the user is one of its admins (role_id=1) AND
    # no other admin remains. Orgs that still have another admin are kept; the
    # user is simply removed from them via the membership cleanup below.
    admin_org_ids = (await db_session.execute(
        select(UserOrganization.org_id).where(
            UserOrganization.user_id == user_id,
            UserOrganization.role_id == ADMIN_ROLE_ID,
        )
    )).scalars().all()

    # Returned to the caller: billing lives outside this API, and whoever runs it
    # has to stop charging for these organizations.
    deleted_org_ids: list[int] = []

    for org_id in admin_org_ids:
        other_admins = (await db_session.execute(
            select(func.count()).select_from(UserOrganization).where(
                UserOrganization.org_id == org_id,
                UserOrganization.role_id == ADMIN_ROLE_ID,
                UserOrganization.user_id != user_id,
            )
        )).scalar_one()

        if other_admins:
            # Another admin remains, so keep the org and only drop this membership.
            continue

        org = (await db_session.execute(
            select(Organization).where(Organization.id == org_id)
        )).scalars().first()
        if not org:
            continue

        # Capture every member so we can invalidate their cached sessions; their
        # UserOrganization rows are removed via the CASCADE on the org FK.
        member_ids = (await db_session.execute(
            select(UserOrganization.user_id).where(UserOrganization.org_id == org_id)
        )).scalars().all()

        logging.warning(
            "AUDIT: Organization auto-deleted on user deletion - "
            f"org_id={org_id}, org_uuid={org.org_uuid}, org_name={org.name}, "
            f"triggered_by_user_id={user_id}"
        )

        await db_session.delete(org)
        await db_session.flush()
        deleted_org_ids.append(org_id)

        for member_id in member_ids:
            _invalidate_session_cache(member_id)

    # Connected CRMs (EE) capture the member's contacts to remove or
    # anonymize, while the memberships still say which orgs they were in.
    await notify_ee_user_deleting(user_id, db_session)

    # Lessons taken out of a course keep their learners' progress aside.
    from src.services.courses.activities.removed import forget_user

    await forget_user(user_id, db_session)

    # Remove any remaining org memberships (no CASCADE on this FK). Memberships
    # of orgs deleted above are already gone via the org-level CASCADE.
    user_orgs = (await db_session.execute(
        select(UserOrganization).where(UserOrganization.user_id == user_id)
    )).scalars().all()
    for uo in user_orgs:
        await db_session.delete(uo)

    await db_session.flush()

    # Delete user (all other FKs have ondelete="CASCADE")
    await db_session.delete(user)
    await db_session.commit()

    # Best-effort deletion confirmation email.
    if deleted_email:
        try:
            from src.services.users.emails import send_account_deleted_email
            send_account_deleted_email(deleted_email, deleted_username or "")
        except Exception:
            logging.exception("send_account_deleted_email failed")

    return {"detail": "User deleted successfully", "deleted_org_ids": deleted_org_ids}


# Utils & Security functions


async def security_get_user(request: Request, db_session: AsyncSession, email: str) -> User | None:
    """
    Get user by email for security/authentication purposes.

    Returns None if user doesn't exist (rather than throwing an exception)
    to allow the caller to handle the "user not found" case appropriately
    and prevent email enumeration vulnerabilities.
    """
    # Check if user exists
    statement = select(User).where(User.email == email)
    user = (await db_session.execute(statement)).scalars().first()

    if not user:
        return None

    # SECURITY: a shadow member is only ever acted as through an impersonation
    # token, never signed in to, whatever minted a session for its address.
    if is_shadow_email(user.email):
        return None

    user = User(**user.model_dump())

    return user


## 🔒 RBAC Utils ##


async def rbac_check(
    request: Request,
    current_user: PublicUser | AnonymousUser,
    action: Literal["create", "read", "update", "delete"],
    user_uuid: str,
    db_session: AsyncSession,
):
    if action == "create" or action == "read":
        if current_user.id == 0:  # if user is anonymous
            return True
        else:
            await authorization_verify_based_on_roles_and_authorship(
                request, current_user.id, "create", "user_x", db_session
            )

    else:
        await authorization_verify_if_user_is_anon(current_user.id)

        # if user is the same as the one being read
        if current_user.user_uuid == user_uuid:
            return True

        await authorization_verify_based_on_roles_and_authorship(
            request, current_user.id, action, user_uuid, db_session
        )


## 🔒 RBAC Utils ##
