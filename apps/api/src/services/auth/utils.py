import logging
import os
import random
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse
from fastapi import Depends, HTTPException, Request
import httpx
from sqlmodel import select, func
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.events.database import get_db_session
from src.db.users import User, UserCreate, UserRead
from src.security.auth import get_current_user
from src.services.users.users import (
    create_user,
    create_user_without_org,
    inbox_unproven,
)
from src.services.security.rate_limiting import get_client_ip
from src.services.security.account_lockout import update_login_info
from src.services.audit.audit import record_audit_event
from src.db.user_audit_events import UserAuditEventType


logger = logging.getLogger(__name__)

# Emit the "audience not configured" error at most once per process to
# avoid flooding logs on every login attempt.
_LOGGED_MISSING_GOOGLE_CLIENT_ID = False

# Accept either spelling. The API originally read only the _OAUTH_ name, while
# the CLI env template and the web app provision the very same value as
# LEARNHOUSE_GOOGLE_CLIENT_ID, so a deployment that had the client id all along
# still ran with audience verification disabled.
GOOGLE_CLIENT_ID_ENV_VARS = (
    "LEARNHOUSE_GOOGLE_OAUTH_CLIENT_ID",
    "LEARNHOUSE_GOOGLE_CLIENT_ID",
)


def get_expected_google_client_id() -> Optional[str]:
    """Return the configured Google OAuth client_id, or ``None`` if unset."""
    for name in GOOGLE_CLIENT_ID_ENV_VARS:
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip()
    return None


async def _verify_google_token_audience(access_token: str) -> None:
    """
    Verify that ``access_token`` was minted for our Google OAuth client.

    Google's userinfo endpoint returns the account's email for any valid
    access token regardless of audience (``aud``/client_id). Without an
    explicit audience check, an access token obtained by a different OAuth
    app (e.g. one the victim authorized for an attacker-hosted site) could
    be replayed against ``/auth/oauth`` to impersonate the victim. Calling
    the tokeninfo endpoint first and comparing ``aud`` to our registered
    client_id closes that confused-deputy window.

    If no client_id is configured we fail closed: Google sign-in is refused
    for the whole deployment until an operator sets one of
    ``LEARNHOUSE_GOOGLE_OAUTH_CLIENT_ID`` / ``LEARNHOUSE_GOOGLE_CLIENT_ID``.
    """
    global _LOGGED_MISSING_GOOGLE_CLIENT_ID

    expected_client_id = get_expected_google_client_id()
    if not expected_client_id:
        # Fail closed. Falling through here meant the check was off by default
        # (nothing in a stock deployment sets the variable), so any Google access
        # token, including one minted by an attacker's own OAuth client for a
        # victim who signed in on the attacker's site, was accepted as proof of
        # identity and exchanged for a full LearnHouse session.
        if not _LOGGED_MISSING_GOOGLE_CLIENT_ID:
            logger.error(
                "Google sign-in is refused: neither LEARNHOUSE_GOOGLE_OAUTH_CLIENT_ID "
                "nor LEARNHOUSE_GOOGLE_CLIENT_ID is set, so the OAuth audience cannot "
                "be verified. Set one to your Google OAuth client_id to enable it."
            )
            _LOGGED_MISSING_GOOGLE_CLIENT_ID = True
        raise HTTPException(
            status_code=401,
            detail="Google sign-in is not configured on this server",
        )

    async with httpx.AsyncClient(timeout=5) as client:
        r = await client.get(
            "https://oauth2.googleapis.com/tokeninfo",
            params={"access_token": access_token},
        )
    if r.status_code != 200:
        raise HTTPException(
            status_code=401,
            detail="Google token could not be validated",
        )
    body = r.json()
    aud = body.get("aud") or body.get("azp")
    if aud != expected_client_id:
        # Do not echo the presented aud; it could leak which third-party
        # app the attacker tried to reuse.
        logger.warning(
            "Google OAuth audience mismatch: token aud did not match our client_id"
        )
        raise HTTPException(
            status_code=401,
            detail="Google token was not issued for this application",
        )


async def get_google_user_info(access_token: str):
    # Validate audience before trusting userinfo (confused-deputy guard).
    await _verify_google_token_audience(access_token)

    url = "https://www.googleapis.com/oauth2/v3/userinfo"
    headers = {"Authorization": f"Bearer {access_token}"}
    async with httpx.AsyncClient() as client:
        response = await client.get(url, headers=headers)

    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail="Failed to fetch user info from Google",
        )

    return response.json()


_GOOGLE_AVATAR_DOMAINS = ("googleusercontent.com", "ggpht.com")


def _picture_host(url: str) -> Optional[str]:
    """Malformed profile metadata must never prevent a sign-in."""
    try:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or parsed.username is not None:
            return None
        # Accessing port validates its syntax and range.
        _ = parsed.port
        return parsed.hostname
    except ValueError:
        return None


def _clean_google_picture_url(raw_url: object) -> str:
    """Return a trimmed HTTP(S) Google profile photo URL, or ``""``."""
    if not isinstance(raw_url, str):
        return ""
    candidate = raw_url.strip()
    return candidate if _picture_host(candidate) else ""


def _should_refresh_google_avatar(stored_avatar: Optional[str]) -> bool:
    """Whether a Google sign-in may replace the stored ``avatar_image``.

    Google hands out the profile photo as a signed ``googleusercontent.com``
    (or legacy ``ggpht.com``) URL that expires, so the URL stored at signup
    eventually 404s. Sign-in refreshes it, and also fills an account that has
    no avatar yet. A locally uploaded avatar is a bare filename and any other
    URL was set deliberately, so both are left alone.
    """
    if not stored_avatar or not stored_avatar.strip():
        return True
    host = _picture_host(stored_avatar.strip()) or ""
    return any(
        host == domain or host.endswith(f".{domain}")
        for domain in _GOOGLE_AVATAR_DOMAINS
    )


async def _drop_unverified_sso_links(user_id: int, db_session: AsyncSession) -> None:
    """Detach identity-provider links made before the owner proved the inbox.

    Same reasoning as the password drop in the pre-hijack guard: an org's IdP
    that provisioned or linked this account while it was unclaimed must not
    keep signing in as the real owner. SSO lives in the Enterprise Edition, so
    it does the removal through its hook; without EE there is nothing to drop.
    """
    from src.core.ee_hooks import get_ee_hooks

    hooks = get_ee_hooks()
    if hooks is not None and hasattr(hooks, "revoke_unverified_sso_links"):
        await hooks.revoke_unverified_sso_links(user_id, db_session)


async def claim_account_on_inbox_proof(
    user: User,
    db_session: AsyncSession,
    *,
    drop_admin_set_password: bool = True,
    pending_changes: bool = False,
) -> None:
    """Run when a sign-in proves the caller controls the account's inbox
    (Google, an emailed magic link).

    Pre-hijack guard: a password set by someone who never proved control of
    this inbox (an unverified or self-hosted signup, or one an org admin chose
    through the admin API and the owner never changed) must not survive the
    real owner signing in. Drop it and end every session opened before the
    proof, whether or not there was a password; the owner can set a password
    via reset. SSO links made while the account was unclaimed go too. ``drop_admin_set_password`` also drops a password an org admin
    chose through the admin API that the owner never changed.
    ``pending_changes`` commits the caller's own edits to ``user`` in the same
    write.
    """
    untrusted_account = not user.email_verified or inbox_unproven(user)
    untrusted_password = bool(user.password) and (
        untrusted_account
        or (
            drop_admin_set_password
            and user.signup_method == "admin_api"
            and user.password_changed_at is None
        )
    )
    if not (untrusted_account or untrusted_password):
        if pending_changes:
            db_session.add(user)
            await db_session.commit()
            await db_session.refresh(user)
        return

    if untrusted_password:
        user.password = ""
    # Stamped without a password too: an org that provisioned the account
    # passwordless may still hold a session it opened before the owner showed up.
    # Whole seconds: the session minted right after this carries an
    # integer ``iat`` and must not count as issued before the change.
    user.password_changed_at = datetime.now(timezone.utc).replace(
        tzinfo=None, microsecond=0
    )
    if untrusted_account:
        user.email_verified = True
        user.email_verified_at = datetime.now(timezone.utc).isoformat()

    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    if user.id is None:
        return
    from src.security.auth import revoke_user_sessions_before

    revoke_user_sessions_before(user.id)
    await _drop_unverified_sso_links(user.id, db_session)


async def signWithGoogle(
    request: Request,
    access_token: str,
    email: str,
    org_id: Optional[int] = None,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
    outcome: Optional[dict] = None,
):
    """``outcome`` (optional) is filled with ``joined``: whether this sign-in
    made the account a member of ``org_id``. The returned user's email is the
    address Google verified."""
    if outcome is not None:
        outcome["joined"] = False
    # Google
    google_user = await get_google_user_info(access_token)

    # SECURITY: trust only the email Google returns *and* explicitly marks as
    # verified. Previously this fell back to the body-supplied ``email`` when
    # Google omitted it (which happens whenever the access token was minted
    # without the ``email`` scope), letting an attacker with any valid Google
    # token impersonate any LearnHouse user whose address they knew. The body
    # ``email`` field is kept in the request schema for backward compatibility
    # but is no longer used for identity resolution.
    google_email = google_user.get("email")
    google_email_verified = google_user.get("email_verified")
    # SECURITY: Google's userinfo/tokeninfo endpoints sometimes serialise
    # ``email_verified`` as the JSON *string* ``"true"``/``"false"`` (notably
    # the v1/v2 userinfo and some Workspace federated accounts) rather than a
    # native boolean. A plain truthiness test (``not google_email_verified``)
    # treats the string ``"false"`` as verified, which would let an attacker
    # who controls an *unverified* Google account matching a victim's address
    # take over the LearnHouse account. Accept only an explicit boolean ``True``
    # or the string ``"true"`` (case-insensitive).
    if isinstance(google_email_verified, str):
        email_is_verified = google_email_verified.strip().lower() == "true"
    else:
        email_is_verified = google_email_verified is True
    if not google_email or not email_is_verified:
        raise HTTPException(
            status_code=401,
            detail="Google did not return a verified email for this account",
        )
    # Normalise to lower-case to match the DB unique-ish invariant on email.
    user_email = google_email.strip().lower()

    # Match existing accounts case-insensitively. Local email/password signups
    # store the email exactly as submitted (no lower-casing), so an account
    # registered as "Victim@Gmail.com" would NOT be matched by an exact compare
    # against the lower-cased Google address. That mismatch would silently
    # create a duplicate account (or raise on a case-insensitive unique index),
    # stranding the user in an empty second account or breaking OAuth login.
    user = (await db_session.execute(
        select(User).where(func.lower(User.email) == user_email)
    )).scalars().first()

    google_picture = _clean_google_picture_url(google_user.get("picture"))
    if not user:
        # Extract user data with safe defaults
        given_name = google_user.get("given_name", "")
        family_name = google_user.get("family_name", "")

        # Generate username more robustly
        username_parts = []
        if given_name:
            username_parts.append(given_name)
        if family_name:
            username_parts.append(family_name)

        # If no name parts available, use part of email
        if not username_parts and user_email and "@" in user_email:
            email_prefix = user_email.split("@")[0]
            if email_prefix:  # Make sure it's not empty
                username_parts.append(email_prefix)

        # If still no parts, use a default
        if not username_parts:
            username_parts.append("user")

        # Use a wide random suffix to make username collisions vanishingly
        # unlikely. The previous 2-digit suffix (only 90 possible values) made
        # collisions probable for common names/email prefixes; a collision
        # bubbles up from create_user[_without_org] as a 400 "already in use",
        # which permanently blocks an otherwise-new Google account from signing
        # up because the conflict is on the generated username, not the email.
        username = "".join(username_parts) + str(random.randint(100000, 999999))

        user_object = UserCreate(
            email=user_email,
            username=username,
            password="",
            first_name=given_name,
            last_name=family_name,
            avatar_image=google_picture,
        )

        if org_id is not None:
            # The caller accepts the address's invitation (or closes it) next.
            user = await create_user(
                request, db_session, current_user, user_object, org_id, is_oauth=True, signup_provider="google",
                keep_invitations=True,
            )
            if outcome is not None:
                outcome["joined"] = True

            return user
        else:
            user = await create_user_without_org(
                request, db_session, current_user, user_object, is_oauth=True, signup_provider="google"
            )

            return user

    # Grants held for this address until it was proven (EE: CRM rules).
    newly_verified = not user.email_verified
    # Backfill signup_method for existing users who sign in with Google
    needs_update = False
    if not user.signup_method:
        user.signup_method = "google"
        needs_update = True

    # Refresh the Google profile photo. It used to be written only when the
    # account was created, so a signed URL that later expired stayed dead
    # forever and the UI fell back to the default avatar.
    avatar_refreshed = False
    if (
        google_picture
        and _should_refresh_google_avatar(user.avatar_image)
        and user.avatar_image != google_picture
    ):
        user.avatar_image = google_picture
        needs_update = True
        avatar_refreshed = True

    await claim_account_on_inbox_proof(user, db_session, pending_changes=needs_update)

    if avatar_refreshed and user.id is not None:
        from src.routers.users import _invalidate_session_cache

        _invalidate_session_cache(user.id)

    if newly_verified and user.id is not None:
        from src.core.ee_hooks import notify_ee_email_verified

        notify_ee_email_verified(user.id)

    # If the caller supplied (and the router validated, via a pending invite)
    # an ``org_id``, an *existing* user signing in with Google must still be
    # added to that organization. The new-user branch above does this through
    # ``create_user``; previously the existing-user branch dropped ``org_id``
    # entirely, so a person who already had a LearnHouse account and accepted
    # an org invite via Google was authenticated but never actually joined the
    # org. We mirror create_user's behaviour: enforce the member quota, avoid
    # double-counting on repeat logins, then create the membership link.
    if org_id is not None and user.id is not None:
        from src.db.user_organizations import UserOrganization
        from src.security.features_utils.usage import (
            check_limits_with_usage,
            increase_feature_usage,
        )

        existing_membership = (await db_session.execute(
            select(UserOrganization).where(
                (UserOrganization.user_id == user.id)
                & (UserOrganization.org_id == org_id)
            )
        )).scalars().first()

        if not existing_membership:
            await check_limits_with_usage("members", org_id, db_session)
            user_organization = UserOrganization(
                user_id=user.id,
                org_id=org_id,
                role_id=4,
                creation_date=str(datetime.now()),
                update_date=str(datetime.now()),
            )
            db_session.add(user_organization)
            await db_session.commit()
            await db_session.refresh(user_organization)
            if outcome is not None:
                outcome["joined"] = True
            await increase_feature_usage("members", org_id, db_session)

            # /users/session is served from a 10 minute Redis cache keyed on the
            # user id, and it is what the frontend reads the org list from. Every
            # other membership change busts it (join_org, role changes, removals);
            # this one did not, so the user landed in the org they had just joined
            # with the pre-join role list (no membership, member-only UI hidden)
            # until the cache expired on its own.
            from src.routers.users import _invalidate_session_cache

            _invalidate_session_cache(user.id)

            # Existing account joining a new org: the account-creation welcome
            # only fires for brand new users, so without this the OAuth-invite
            # path lands them in an org they were never told about.
            from src.services.analytics import events as analytics_events
            from src.services.analytics.analytics import track
            from src.services.orgs.join_notifications import notify_user_joined_org

            await track(
                event_name=analytics_events.USER_JOINED_ORG,
                org_id=org_id,
                user_id=user.id,
                properties={"join_method": "google"},
            )
            await notify_user_joined_org(request, db_session, user, org_id)

    # Update last login info
    client_ip = get_client_ip(request)
    await update_login_info(user, client_ip, db_session)

    # Durable connection record for the per-student audit log (SSO path).
    await record_audit_event(
        event_type=UserAuditEventType.LOGIN,
        user_id=user.id,
        org_id=org_id,
        ip=client_ip,
        user_agent=request.headers.get("user-agent"),
        metadata={"method": "google"},
    )

    return UserRead.model_validate(user)
