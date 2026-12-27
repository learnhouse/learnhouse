import asyncio
import logging
from typing import Optional, Union
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.events.database import get_db_session
from src.db.users import AnonymousUser, APITokenUser, PublicUser, BackofficeAPITokenUser, User, UserRead
from src.services.users.users import security_get_user
from config.config import get_learnhouse_config
from pydantic import BaseModel
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
import jwt
from jwt.exceptions import PyJWTError
from datetime import datetime, timedelta, timezone
from src.services.users.users import security_verify_password
from src.security.security import ALGORITHM, SECRET_KEY, security_hash_password
from src.security.embed_session import enforce_embed_scope
from src.security.impersonation import (
    CODE_DENIED as IMPERSONATION_CODE_DENIED,
    CODE_ENDED as IMPERSONATION_CODE_ENDED,
    CODE_WRONG_ORG as IMPERSONATION_CODE_WRONG_ORG,
    REASON_TOKEN_EXPIRED as IMPERSONATION_REASON_TOKEN_EXPIRED,
    context_from_claims,
    error_detail as impersonation_error_detail,
    impersonation_end_reason,
    report_denied as report_impersonation_denied,
    report_misplaced as report_misplaced_impersonation,
    request_policy as impersonation_request_policy,
    resolve_credential as resolve_impersonation_credential,
    set_impersonation,
)
from src.security.session_context import (
    AMR_CLAIM,
    AUTH_METHOD_API_TOKEN,
    AUTH_METHOD_EMBED,
    AUTH_METHOD_IMPERSONATION,
    CUSTOM_DOMAIN_CLAIM,
    LEGACY_GRACE_CLAIM,
    SORG_CLAIM,
    SessionProvenance,
    set_session_provenance,
)


def _publish_session_provenance(amr, org_id, legacy_grace_expires=None, custom_domain=False) -> None:
    """Store the current request's session provenance for the org-policy gates.

    Coerces ``sorg`` to int defensively (JWT numbers survive as int, but a
    hand-crafted token could carry a string). Never raises: provenance is an
    enrichment, and a bad claim must not break authentication itself.
    """
    try:
        parsed_org = int(org_id) if org_id is not None else None
    except (TypeError, ValueError):  # pragma: no cover - defensive coercion of a hand-crafted claim
        parsed_org = None
    try:
        parsed_grace = int(legacy_grace_expires) if legacy_grace_expires is not None else None
    except (TypeError, ValueError):  # pragma: no cover - defensive coercion of a hand-crafted claim
        parsed_grace = None
    set_session_provenance(
        SessionProvenance(
            amr=amr,
            org_id=parsed_org,
            legacy_grace_expires=parsed_grace,
            custom_domain=custom_domain is True,
        )
    )


# SECURITY: Pre-computed Argon2 hash of an unknown password. Verifying a
# submitted password against this hash takes roughly the same wall-clock time
# as verifying against a real user's hash, so an attacker cannot distinguish
# "user exists, wrong password" from "user does not exist" by timing the login
# endpoint. The value is computed once at import time so we do not re-hash on
# every unauthenticated attempt.
_DUMMY_PASSWORD_HASH = security_hash_password("unused-sentinel-for-timing-equalization")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def resolve_acting_user_id(
    current_user: Union[PublicUser, AnonymousUser, APITokenUser, BackofficeAPITokenUser],
) -> int:
    """Return the real user id behind an authenticated principal.

    API tokens authenticate as APITokenUser with id=0 (the token id, not a
    user id). The real user is APITokenUser.created_by_user_id. Use this
    whenever a check needs a real user_id (ResourceAuthor lookups, org
    admin/role checks, author comparisons) so tokens resolve to their
    creator instead of silently failing against id=0.
    """
    if isinstance(current_user, (APITokenUser, BackofficeAPITokenUser)):
        return current_user.created_by_user_id
    return current_user.id


#### JWT Auth Configuration ####################################################
JWT_SECRET_KEY = SECRET_KEY
# Dev mode only affects whether expiration is VERIFIED, not whether it's SET
# This ensures tokens created in dev mode will expire if the app switches to production
JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=8)
JWT_COOKIE_SAMESITE = "lax"
JWT_COOKIE_SECURE = True
JWT_COOKIE_DOMAIN = get_learnhouse_config().hosting_config.cookie_config.domain
JWT_COOKIE_NAME = "LH_access"


def extract_jwt_from_request(request: Request) -> Optional[str]:
    """Extract JWT token from Authorization header or cookies.

    Authorization header takes precedence over cookies to ensure
    explicit token passing works even if stale cookies exist.
    """
    # Try Authorization header first (standard API behavior)
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer ") and not auth_header.lower().startswith("bearer lh_"):
        return auth_header[7:].strip()

    # Fall back to cookies (for browser-based requests without explicit token)
    token = request.cookies.get(JWT_COOKIE_NAME)
    if token:
        return token

    return None


def decode_jwt(token: str) -> Optional[dict]:
    """
    Decode and validate a JWT token.

    SECURITY NOTES:
    - Always requires 'sub' (subject) claim
    - In production, requires and verifies 'exp' (expiration) claim
    - In dev mode, expiration verification is skipped for convenience,
      but tokens should still have exp set (for when mode changes)
    - Uses explicit algorithm list to prevent algorithm confusion attacks
    """
    try:
        # SECURITY: Always require sub and exp claims, always verify expiration.
        # Dev mode no longer bypasses JWT expiration to prevent leaked tokens
        # from being valid forever if dev mode is accidentally left on.
        decode_options = {"require": ["exp", "sub"]}

        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=[ALGORITHM],  # Explicit algorithm prevents confusion attacks
            options=decode_options
        )
        return payload
    except PyJWTError:
        return None


#### JWT Auth Configuration ####################################################


#### Classes ####################################################


class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username: str | None = None


#### Classes ####################################################
async def authenticate_user(
    request: Request,
    email: str,
    password: str,
    db_session: AsyncSession,
) -> User | bool:
    user = await security_get_user(request, db_session, email)
    if not user:
        # SECURITY: run a real password-verify against a dummy hash so
        # unknown-user responses take roughly the same time as known-user
        # wrong-password responses. Without this, an attacker can enumerate
        # accounts via response timing alone (Argon2 verify is slow, skipping
        # it is fast).
        security_verify_password(password, _DUMMY_PASSWORD_HASH)
        return False
    if not user.password:
        # SECURITY: accounts with no local password (Google/SSO signups,
        # admin-provisioned users, anonymized users) store an empty sentinel.
        # pwdlib raises UnknownHashError on it, which escaped as a 500 and made
        # "this address has an SSO account" distinguishable from "unknown
        # address", the very oracle the dummy-hash branch above exists to close.
        # Treat it exactly like an unknown user, timing included.
        security_verify_password(password, _DUMMY_PASSWORD_HASH)
        return False
    if not security_verify_password(password, user.password):
        return False
    return user


def create_access_token(data: dict, expires_delta: timedelta | None = None):
    """
    Create a JWT access token.

    SECURITY: always sets ``exp`` and ``iat`` claims. ``iat`` lets
    :func:`get_current_user` enforce both password-change-based revocation and
    the logout blocklist (see :func:`revoke_user_sessions_before`), neither of
    which can work on tokens missing an issuance timestamp.

    Also stamps ``type: "access"`` so a token minted for one role can never be
    spent in the other; see the token-type gate in :func:`get_current_user`.
    """
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        # SECURITY: Always set expiration (8 hours default)
        expire = now + JWT_ACCESS_TOKEN_EXPIRES
    to_encode.update({"exp": expire, "iat": now})
    # setdefault, not update: a caller that deliberately names its own type wins.
    to_encode.setdefault("type", "access")
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


# Users must be able to come back after a two-week break (a holiday, a school
# vacation, a sprint spent elsewhere) and still be signed in.
MIN_REFRESH_TOKEN_DAYS = 14
DEFAULT_REFRESH_TOKEN_DAYS = 30


def _refresh_token_lifetime() -> timedelta:
    """Resolve how long a user may stay away before they must sign in again.

    This is the *inactivity* window: every successful refresh mints a brand-new
    refresh token with a full lifetime, so an active user is never signed out.
    Only a user who does not open the app at all for this long loses their
    session.

    Overridable with ``LEARNHOUSE_AUTH_REFRESH_TOKEN_DAYS`` for operators who
    want a longer or shorter window, but never below
    ``MIN_REFRESH_TOKEN_DAYS``, since a shorter window is nearly always a
    misconfiguration that shows up as users complaining they get logged out.
    """
    import os
    raw = os.environ.get("LEARNHOUSE_AUTH_REFRESH_TOKEN_DAYS")
    if raw:
        try:
            days = int(raw)
            return timedelta(days=max(days, MIN_REFRESH_TOKEN_DAYS))
        except (TypeError, ValueError):
            pass
    return timedelta(days=DEFAULT_REFRESH_TOKEN_DAYS)


JWT_REFRESH_TOKEN_EXPIRES = _refresh_token_lifetime()
JWT_REFRESH_COOKIE_NAME = "LH_refresh"


def create_refresh_token(data: dict, expires_delta: timedelta | None = None):
    """
    Create a JWT refresh token.

    Always sets ``exp``, ``iat`` and a random ``jti``. ``iat`` is required
    for logout/password-change revocation to apply to refresh tokens;
    ``jti`` enables one-time-use rotation with replay detection.
    """
    import secrets as _secrets
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + JWT_REFRESH_TOKEN_EXPIRES
    to_encode.update({
        "exp": expire,
        "iat": now,
        "type": "refresh",
        "jti": _secrets.token_urlsafe(16),
    })
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def _get_revocation_redis_client():
    """Return a Redis client for the session-revocation blocklist, or ``None``
    if Redis isn't configured. Failing open is acceptable here because JWTs
    still honour ``exp`` and ``password_changed_at``; the blocklist is a
    defense-in-depth timer, not the only wall.
    """
    try:
        from src.core.redis import get_redis_client
        return get_redis_client()
    except Exception:
        return None


def revoke_user_sessions_before(user_id: int, cutoff: Optional[datetime] = None) -> bool:
    """
    Record that any JWT for ``user_id`` issued strictly before ``cutoff`` (or
    now, if omitted) must be rejected by :func:`get_current_user`. Safe to
    call on every logout; the key is written with a TTL that matches the
    longest possible session so old keys garbage-collect themselves.
    """
    ts = (cutoff or datetime.now(timezone.utc)).replace(microsecond=0)
    r = _get_revocation_redis_client()
    if r is None:
        return False
    try:
        r.setex(
            f"jwt_revoked_before:{user_id}",
            int(JWT_REFRESH_TOKEN_EXPIRES.total_seconds()),
            int(ts.timestamp()),
        )
        return True
    except Exception:
        return False


def _is_token_revoked_for_user(user_id: int, token_iat: Optional[datetime]) -> bool:
    if token_iat is None:
        # Without ``iat`` we cannot compare, so treat as potentially revoked only
        # if the user has an active revocation key. This prevents pre-upgrade
        # tokens from silently bypassing logout once the key is set.
        r = _get_revocation_redis_client()
        if r is None:
            return False
        try:
            raw = r.get(f"jwt_revoked_before:{user_id}")
            return raw is not None
        except Exception:
            return False

    r = _get_revocation_redis_client()
    if r is None:
        return False
    try:
        raw = r.get(f"jwt_revoked_before:{user_id}")
    except Exception:
        return False
    if raw is None:
        return False
    try:
        cutoff_ts = int(raw)
    except (TypeError, ValueError):
        return False
    return int(token_iat.timestamp()) < cutoff_ts


def decode_refresh_token(token: str) -> Optional[dict]:
    """
    Decode and validate a refresh JWT token.

    SECURITY: Always requires expiration claim for refresh tokens.
    Dev mode does not affect refresh token validation.
    """
    try:
        # SECURITY: Always verify expiration for refresh tokens
        decode_options = {"require": ["exp", "sub"]}

        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=[ALGORITHM],
            options=decode_options
        )
        if payload.get("type") != "refresh":
            return None
        return payload
    except PyJWTError:
        return None


def _mark_refresh_jti_used(user_id: int, jti: str) -> bool:
    """
    Atomically record a refresh token jti as consumed. Returns True on the
    first call for a given jti and False for every subsequent replay.

    A replayed jti is a strong theft signal; callers should revoke all of
    the user's sessions.
    """
    r = _get_revocation_redis_client()
    if r is None:
        # Redis unavailable: fail open for usability (tokens still honour exp
        # and password_changed_at). This is the same defense-in-depth posture
        # as the logout blocklist.
        return True
    try:
        # NX + TTL = set-if-not-exists, auto-cleanup after the full refresh
        # window so keys don't accumulate forever.
        ok = r.set(
            f"refresh_used:{user_id}:{jti}",
            "1",
            nx=True,
            ex=int(JWT_REFRESH_TOKEN_EXPIRES.total_seconds()),
        )
        return bool(ok)
    except Exception:
        return True


# Grace window for benign refresh-token replays. A concurrent or retried
# refresh (multiple browser tabs sharing the cookie jar, a network retry)
# re-presents the SAME refresh jti within milliseconds. Without a grace
# window, the second presentation trips one-time-use replay detection and
# revokes EVERY session for the user, the classic "I keep getting logged
# out" bug. Within this window we instead re-serve the exact rotated pair the
# first call issued. Only a replay AFTER the window is treated as theft.
#
# 30 seconds turned out to be far too tight in production. Legitimate replays
# routinely arrive minutes apart, not milliseconds:
#   - A server-rendered page consumes the refresh token, and the browser only
#     re-presents it on the next client-side refresh.
#   - A laptop is suspended mid-refresh and resumes later on the old cookie.
#   - A background tab wakes up and refreshes with a cookie another tab has
#     already rotated.
#   - A slow/flaky mobile connection retries after a long timeout.
# Every one of those was being classified as token theft, which revokes ALL of
# the user's sessions on ALL devices. Five minutes keeps genuine replay
# detection meaningful (a stolen token reused hours or days later is still
# caught) while making the common benign cases non-fatal.
REFRESH_GRACE_WINDOW_SECONDS = 5 * 60


def _store_refresh_grace(
    user_id: int, jti: str, access_token: str, refresh_token: str
) -> None:
    """Cache the rotated token pair issued when ``jti`` was first consumed, so
    a concurrent/retried refresh re-presenting the same ``jti`` within
    :data:`REFRESH_GRACE_WINDOW_SECONDS` can be served the same pair instead of
    being treated as theft."""
    r = _get_revocation_redis_client()
    if r is None:
        return
    try:
        import json as _json
        r.setex(
            f"refresh_grace:{user_id}:{jti}",
            REFRESH_GRACE_WINDOW_SECONDS,
            _json.dumps(
                {"access_token": access_token, "refresh_token": refresh_token}
            ),
        )
    except Exception:
        return


def _get_refresh_grace(user_id: int, jti: str) -> Optional[dict]:
    """Return the cached rotated pair for a recently-consumed ``jti`` (issued
    within the grace window), or ``None`` if there is no live grace entry."""
    r = _get_revocation_redis_client()
    if r is None:
        return None
    try:
        import json as _json
        raw = r.get(f"refresh_grace:{user_id}:{jti}")
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        data = _json.loads(raw)
        if (
            isinstance(data, dict)
            and data.get("access_token")
            and data.get("refresh_token")
        ):
            return data
        return None
    except Exception:
        return None


# Lost-rotation recovery. The grace window only covers replays that arrive
# within minutes. The common case it misses: the refresh response that
# carried the rotated cookie never reached the browser (the tab was closed or
# navigated mid-request, the laptop slept, the connection dropped). The
# browser keeps the consumed token and presents it again hours or days later,
# which used to be classified as theft and revoked every session the user had
# on every device. Production logs showed exactly that: replays of tokens
# 30-50+ hours old.
#
# So each rotation also records which token replaced the consumed one. When a
# consumed token comes back after the grace window:
#   - if its successor was never presented, the rotation was lost in transit
#     and the session is recovered with a fresh pair, once per token;
#   - if its successor was already used, someone else holds the chain, which
#     is still treated as theft.
# The successor claimed by a recovery is dead: if it is ever presented it is a
# replay with no successor, so it revokes. Together with the once-per-token
# cap this keeps two holders of a chain from recovering each other's tokens
# back and forth. Only jti strings are stored, never tokens.


def _record_refresh_successor(user_id: int, jti: str, successor_jti: str) -> None:
    """Remember that ``successor_jti`` replaced the consumed ``jti``, for as
    long as either token could still be presented."""
    r = _get_revocation_redis_client()
    if r is None:
        return
    try:
        r.setex(
            f"refresh_successor:{user_id}:{jti}",
            int(JWT_REFRESH_TOKEN_EXPIRES.total_seconds()),
            successor_jti,
        )
    except Exception:
        return


def _get_refresh_successor(user_id: int, jti: str) -> Optional[str]:
    """The jti that replaced ``jti`` at rotation, or ``None`` if unknown."""
    r = _get_revocation_redis_client()
    if r is None:
        return None
    try:
        raw = r.get(f"refresh_successor:{user_id}:{jti}")
        if raw is None:
            return None
        return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
    except Exception:
        return None


def _mark_refresh_recovered(user_id: int, jti: str) -> bool:
    """Atomically allow ONE lost-rotation recovery per consumed ``jti``.

    Without this cap a thief holding an old token and the real user could keep
    recovering each other's chains forever without ever tripping replay
    detection. A second recovery of the same token is treated as theft."""
    r = _get_revocation_redis_client()
    if r is None:
        return False
    try:
        return bool(
            r.set(
                f"refresh_recovered:{user_id}:{jti}",
                "1",
                nx=True,
                ex=int(JWT_REFRESH_TOKEN_EXPIRES.total_seconds()),
            )
        )
    except Exception:
        return False


def refresh_token_jti(token: str) -> Optional[str]:
    """The ``jti`` of a refresh token this server just minted."""
    payload = decode_refresh_token(token)
    jti = payload.get("jti") if payload else None
    return jti if isinstance(jti, str) else None


async def _verify_api_token_org_boundary(
    request: Request,
    api_token_user: APITokenUser,
    db_session: AsyncSession,
) -> None:
    """
    Global safety net: reject API token requests that target a different organization.

    Checks path parameters for org_id or org_slug and verifies they match
    the token's organization. This runs before any endpoint logic.
    """
    path_params = request.path_params

    # Check org_id in path AND query string. Many list/collection endpoints take
    # org_id as a query parameter (e.g. ?org_id=42), not a path param. Checking
    # only path params let an org-scoped token reach another org's data simply by
    # passing a different org_id in the query string.
    org_id_param = path_params.get("org_id")
    if org_id_param is None:
        org_id_param = request.query_params.get("org_id")
    if org_id_param is not None:
        try:
            if int(org_id_param) != api_token_user.org_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="API token cannot access resources outside its organization",
                )
        except (ValueError, TypeError):
            pass

    # Check org_slug in path AND query string.
    org_slug_param = path_params.get("org_slug")
    if org_slug_param is None:
        org_slug_param = request.query_params.get("org_slug")
    if org_slug_param is not None:
        from src.db.organizations import Organization
        org = (await db_session.execute(
            select(Organization).where(Organization.slug == org_slug_param)
        )).scalars().first()
        if org and org.id != api_token_user.org_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API token cannot access resources outside its organization",
            )


_activity_logger = logging.getLogger(__name__)


def _org_ref_from_request(request: Request) -> tuple[Optional[int], Optional[str], Optional[str]]:
    """Best-effort org reference from the request: (org_id, org_slug, org_uuid).

    Routes are org-scoped by one of these params. org_id is read from path or
    query (?org_id=); slug/uuid come from the path. The slug/uuid -> id lookup
    is deferred to the background task so it stays off the request path.
    """
    org_id: Optional[int] = None
    raw = request.path_params.get("org_id")
    if raw is None:
        raw = request.query_params.get("org_id")
    if raw is not None:
        try:
            org_id = int(raw)
        except (TypeError, ValueError):
            org_id = None
    org_slug = request.path_params.get("org_slug") or request.path_params.get("orgslug")
    org_uuid = request.path_params.get("org_uuid")
    return org_id, org_slug, org_uuid


def _record_activity_from_request(request: Request, user_id: Optional[int]) -> None:
    """Fire-and-forget: mark the authenticated user active for today. Never raises.

    Fully server-side, so it cannot be blocked by ad/tracker blockers.
    """
    try:
        if not user_id:
            return
        org_id, org_slug, org_uuid = _org_ref_from_request(request)
        if not (org_id or org_slug or org_uuid):
            return
        from src.services.security.activity import record_user_activity

        asyncio.create_task(
            record_user_activity(
                user_id, org_id=org_id, org_slug=org_slug, org_uuid=org_uuid
            )
        )
    except Exception:
        _activity_logger.debug("activity scheduling failed (non-fatal)", exc_info=True)


# get_current_user is also called directly (not through Depends) by router-level
# guards such as require_authenticated_user, which FastAPI's per-request
# dependency cache cannot see. Remember the answer on the request so the second
# call doesn't repeat the user query, the revocation check and the activity
# tracking.
_RESOLVED_USER_STATE_KEY = "lh_resolved_current_user"


def _resolved_current_user(request: Request):
    store = getattr(getattr(request, "state", None), "_state", None)
    return store.get(_RESOLVED_USER_STATE_KEY) if isinstance(store, dict) else None


async def get_current_user(
    request: Request,
    db_session: AsyncSession = Depends(get_db_session),
) -> Union[PublicUser, APITokenUser, BackofficeAPITokenUser, AnonymousUser]:
    resolved = _resolved_current_user(request)
    if resolved is not None:
        return resolved
    user = await _resolve_current_user(request, db_session)
    store = getattr(getattr(request, "state", None), "_state", None)
    if isinstance(store, dict):
        store[_RESOLVED_USER_STATE_KEY] = user
    return user


# The platform console's routes. The second is its name before the rename,
# still mounted for older builds (see the console's own router).
_CONSOLE_PREFIXES = ("/api/v1/ee/backoffice", "/api/v1/ee/superadmin")


def _refuse_outside_console(request: Request) -> None:
    """403 for a staff token used anywhere but the platform console.

    A staff token carries a role and scopes, and only the console's own
    permission checks read them. On any other route it would count as the
    staff member who made it, whatever the token was limited to.
    """
    path = request.url.path.rstrip("/")
    if not any(path == prefix or path.startswith(f"{prefix}/") for prefix in _CONSOLE_PREFIXES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Staff API tokens only work on the platform console's API",
        )


async def _resolve_current_user(
    request: Request,
    db_session: AsyncSession,
) -> Union[PublicUser, APITokenUser, BackofficeAPITokenUser, AnonymousUser]:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Step 1: Check for API token (Bearer lh_... or Bearer lh_sa_...)
    auth_header = request.headers.get("Authorization", "").strip()
    auth_lower = auth_header.lower()

    # ORDER MATTERS: the backoffice prefix "lh_sa_" also starts with "lh_",
    # so the broader org-token branch below would shadow it. Keep this
    # branch above the org-token branch (do not reorder for "alphabetical
    # cleanliness") or every backoffice token will silently fall through
    # to org-token validation and fail.
    if auth_lower.startswith("bearer lh_sa_"):
        # Backoffice tokens are an Enterprise Edition credential. On an OSS
        # deployment they can only exist through a lapsed license or a direct
        # DB insert, so refuse before touching the database. This matters
        # because BackofficeAPITokenUser is not an APITokenUser subclass and
        # therefore passes the api-token rejection on core routers.
        from src.security.backoffice import ensure_ee_backoffice_surface

        ensure_ee_backoffice_surface()
        _refuse_outside_console(request)
        token = auth_header[7:].strip()  # strip "Bearer "
        sa_user = await validate_backoffice_api_token(token, db_session)
        if sa_user:
            # No _verify_api_token_org_boundary call: backoffice tokens are
            # cross-org by design and have no org to bind to.
            request.state.user = sa_user
            request.state.is_api_token = True
            request.state.is_backoffice_api_token = True
            _publish_session_provenance(AUTH_METHOD_API_TOKEN, None)
            return sa_user
        raise credentials_exception

    # Case-insensitive check for "Bearer " prefix with lh_ token (org-scoped)
    if auth_lower.startswith("bearer lh_"):
        token = auth_header[7:].strip()  # Remove "Bearer " prefix and trim
        api_token_user = await validate_api_token(token, db_session)
        if api_token_user:
            # Verify org boundary: if the URL contains an org_id or org_slug,
            # ensure it matches the token's organization
            await _verify_api_token_org_boundary(request, api_token_user, db_session)
            request.state.user = api_token_user
            request.state.is_api_token = True
            _publish_session_provenance(
                AUTH_METHOD_API_TOKEN, getattr(api_token_user, "org_id", None)
            )
            return api_token_user
        raise credentials_exception

    # Step 2: Fall back to JWT logic using PyJWT
    # One resolver, shared with the impersonation gate middleware, so the two
    # always agree on what this request is (src.security.impersonation).
    credential = resolve_impersonation_credential(request.headers, request.cookies)
    token = credential.token
    username = None

    # An impersonation resolves to its target user, confirmed against
    # the server-side record. A spent, forged or misplaced one is a 401, never a
    # fall-through to another credential the browser holds.
    if credential.status == "ok":
        return await _resolve_impersonated_user(request, db_session, credential.payload)
    if credential.refused:
        if credential.status == "misplaced":
            report_misplaced_impersonation(
                credential, request.scope.get("method") or "GET", request.scope.get("path") or ""
            )
        raise _impersonation_ended_exception(
            IMPERSONATION_REASON_TOKEN_EXPIRED if credential.status == "expired" else None
        )

    if token:
        payload = decode_jwt(token)
        if payload:
            # Reject tokens minted for a single-purpose flow (e.g. magic-link
            # one-time sign-in, password reset, email verification). Those tokens
            # are only valid at their specific consume endpoint; allowing them as
            # session tokens would let an intercepted single-use token act as a
            # full session for its entire TTL.
            token_purpose = payload.get("purpose")
            SINGLE_USE_PURPOSES = {
                "reset",
                "verify",
                "email_verification",
                "magic_link",
                "magic_login",
                "password_reset",
            }
            if token_purpose in SINGLE_USE_PURPOSES or (
                token_purpose is not None and token_purpose != "session"
            ):
                raise credentials_exception

            # SECURITY: a refresh JWT is signed with the same key and carries the
            # same sub/exp/iat and, via mint_session_tokens, the same
            # ``purpose: "session"``, so the purpose gate alone let one act as a
            # full session token. That granted a stolen refresh token ~30 days of
            # API access instead of 8 hours, with no rotation and none of the
            # one-time-use / replay detection that /auth/refresh applies.
            #
            # Only a token that positively names a non-access type is rejected:
            # access tokens minted before the ``type`` claim existed carry no type
            # at all and are still in live browsers, so requiring "access" would
            # sign every current user out on deploy.
            token_type = payload.get("type")
            if token_type is not None and token_type != "access":
                raise credentials_exception

            # An embed session (minted by a host app for the embed components)
            # only reaches the embed routes, inside its own org. Checked before
            # anything else so a refused request never touches the database.
            if payload.get(AMR_CLAIM) == AUTH_METHOD_EMBED:
                enforce_embed_scope(request, payload.get(SORG_CLAIM))

            username = payload.get("sub")

    token_data = TokenData(username=username)

    if username:
        user = await security_get_user(request, db_session, email=token_data.username)  # type: ignore # treated as an email
        if user is None:
            raise credentials_exception

        token_iat_raw = payload.get("iat") if token else None
        issued_at: Optional[datetime] = None
        if token_iat_raw:
            try:
                issued_at = datetime.fromtimestamp(token_iat_raw, tz=timezone.utc)
            except (TypeError, ValueError, OSError, OverflowError):
                issued_at = None

        # If the user changed their password after this token was issued, the
        # token is stale and must be rejected to force re-authentication.
        pca_raw = getattr(user, "password_changed_at", None)
        if isinstance(pca_raw, datetime) and issued_at is not None:
            if pca_raw.tzinfo is None:
                pca = pca_raw.replace(tzinfo=timezone.utc)
            else:
                pca = pca_raw
            if issued_at < pca:
                raise credentials_exception

        # SECURITY: if the user logged out after this token was issued, reject
        # it. This closes the "stolen token survives logout for its TTL" gap
        # without requiring a full DB-backed session store.
        if user.id is not None and _is_token_revoked_for_user(user.id, issued_at):
            raise credentials_exception

        public_user = PublicUser(**user.model_dump())
        # The backoffice flag is on the row just loaded; seed the per-session
        # memo so RBAC checks later in this request don't query it again.
        backoffice_memo = getattr(db_session, "_backoffice_cache", None)
        if not isinstance(backoffice_memo, dict):
            backoffice_memo = {}
            db_session._backoffice_cache = backoffice_memo
        backoffice_memo[user.id] = bool(getattr(user, "is_backoffice_staff", False))
        remember_user_email(db_session, user)
        if backoffice_memo[user.id]:
            # Outside the platform console a backoffice staff member's own session is an
            # ordinary user's; org access is an impersonation (see
            # src.security.backoffice).
            from src.security.backoffice import block_backoffice_org_bypass

            scope = getattr(request, "scope", None)
            scope = scope if isinstance(scope, dict) else {}
            block_backoffice_org_bypass(user.id, scope.get("path") or "")
        request.state.user = public_user
        request.state.is_api_token = False
        # Publish this session's provenance (how the user authenticated, which
        # org the session was minted for) for the per-org auth-method policy.
        _publish_session_provenance(
            payload.get(AMR_CLAIM),
            payload.get(SORG_CLAIM),
            payload.get(LEGACY_GRACE_CLAIM),
            payload.get(CUSTOM_DOMAIN_CLAIM),
        )
        _record_activity_from_request(request, public_user.id)
        return public_user
    else:
        return AnonymousUser()


def remember_user_email(db_session: AsyncSession, user) -> None:
    """Note the signed-in user's email and whether it is verified, read from
    the row just loaded, for checks later in the request (claiming access
    granted to that email) that would otherwise load the row again."""
    from src.core.session_memo import session_memo

    memo = session_memo(db_session)
    if memo is not None and getattr(user, "id", None):
        memo[("user_email", user.id)] = (getattr(user, "email", None), bool(getattr(user, "email_verified", False)))


def remembered_user_email(db_session: AsyncSession, user_id: int) -> Optional[tuple[str, bool]]:
    """``(email, email_verified)`` noted by ``remember_user_email``, or None."""
    from src.core.session_memo import session_memo

    memo = session_memo(db_session)
    return memo.get(("user_email", user_id)) if memo is not None else None


def _impersonation_ended_exception(reason: Optional[str] = None) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=impersonation_error_detail(IMPERSONATION_CODE_ENDED, reason),
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _request_org_id(request: Request, db_session: AsyncSession) -> Optional[int]:
    """The org a request is scoped to by its path or query, when it names one."""
    org_id, org_slug, org_uuid = _org_ref_from_request(request)
    if org_id is not None:
        return org_id
    if not (org_slug or org_uuid):
        return None
    from src.db.organizations import Organization

    column = Organization.slug if org_slug else Organization.org_uuid
    value = org_slug or org_uuid
    return (await db_session.execute(select(Organization.id).where(column == value))).scalars().first()


async def _resolve_impersonated_user(
    request: Request, db_session: AsyncSession, payload: dict
) -> PublicUser:
    """Resolve an impersonation token to the target user.

    The EE hook confirms the server-side record (live, not revoked, token
    fingerprint, impersonator still allowed, target still a non-staff member
    holding the role the session allows) and returns the target's row. The
    target's own memberships and roles then decide everything, exactly as if
    they had signed in, with no backoffice bypass and no activity tracking.
    """
    ctx = context_from_claims(payload)
    if ctx is None:
        raise _impersonation_ended_exception()
    # The gate middleware already refused what this session may not do; apply
    # the same policy here too, so the resolved principal decides even where
    # the gate did not run.
    method = request.scope.get("method") or "GET"
    path = request.scope.get("path") or ""
    decision = impersonation_request_policy(method, path, ctx)
    if decision is not None:
        code = IMPERSONATION_CODE_DENIED if decision == "swallow" else decision
        report_impersonation_denied(ctx, method, path, code)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=impersonation_error_detail(code))
    from src.core.ee_hooks import get_ee_hooks

    hooks = get_ee_hooks()
    confirm = getattr(hooks, "confirm_impersonation", None) if hooks else None
    if confirm is None:
        raise _impersonation_ended_exception()
    user = await confirm(db_session, ctx)
    if user is None:
        # Say why (revoked, expired, permission changed…) so the badge can.
        raise _impersonation_ended_exception(await impersonation_end_reason(db_session, ctx))

    scoped_org = await _request_org_id(request, db_session)
    if scoped_org is not None and scoped_org != ctx.org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=impersonation_error_detail(IMPERSONATION_CODE_WRONG_ORG),
        )

    label = " ".join(p for p in (user.first_name, user.last_name) if p).strip() or user.username
    confirmed = ctx.confirmed(label)
    public_user = PublicUser(**user.model_dump())
    backoffice_memo = getattr(db_session, "_backoffice_cache", None)
    if not isinstance(backoffice_memo, dict):
        backoffice_memo = {}
        db_session._backoffice_cache = backoffice_memo
    backoffice_memo[user.id] = False
    request.state.user = public_user
    request.state.is_api_token = False
    request.state.impersonation = confirmed
    set_impersonation(confirmed)
    _publish_session_provenance(AUTH_METHOD_IMPERSONATION, ctx.org_id)
    return public_user


async def non_public_endpoint(current_user: UserRead | AnonymousUser):
    if isinstance(current_user, AnonymousUser):
        raise HTTPException(status_code=401, detail="Not authenticated")


async def get_authenticated_user(
    request: Request,
    db_session: AsyncSession = Depends(get_db_session),
) -> Union[PublicUser, APITokenUser, BackofficeAPITokenUser]:
    """
    Dependency that requires authentication.

    SECURITY: Use this for endpoints that should NOT be accessible to anonymous users.
    This prevents enumeration attacks where attackers iterate through IDs to scrape data.

    Returns:
        PublicUser or APITokenUser - never AnonymousUser

    Raises:
        HTTPException 401 if user is not authenticated
    """
    user = await get_current_user(request, db_session)

    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def api_token_user_from(api_token) -> APITokenUser:
    """The request identity for an ``APIToken`` row."""
    # Normalize rights to a plain dict of plain dicts so .get() works everywhere
    raw_rights = api_token.rights
    if raw_rights is None:
        rights = None
    elif isinstance(raw_rights, dict):
        # Already a dict, but inner values might be Pydantic models
        rights = {}
        for k, v in raw_rights.items():
            if isinstance(v, dict):
                rights[k] = v
            elif hasattr(v, 'model_dump'):
                rights[k] = v.model_dump()
            elif hasattr(v, 'dict'):
                rights[k] = v.dict()
            else:
                rights[k] = v
    else:
        # Full Pydantic Rights model
        rights = raw_rights.model_dump() if hasattr(raw_rights, 'model_dump') else raw_rights.dict()

    return APITokenUser(
        id=api_token.id,
        user_uuid=api_token.token_uuid,
        username=f"api_token_{api_token.name}",
        org_id=api_token.org_id,
        rights=rights,
        token_name=api_token.name,
        created_by_user_id=api_token.created_by_user_id,
    )


async def validate_api_token(
    token: str,
    db_session: AsyncSession,
) -> Optional[APITokenUser]:
    """
    Validate an API token and return an APITokenUser if valid.

    Args:
        token: The full token string (lh_...)
        db_session: Database session

    Returns:
        APITokenUser if valid, None otherwise
    """
    from src.services.api_tokens.api_tokens import validate_api_token_for_auth

    # Validate the token using the service
    api_token = await validate_api_token_for_auth(token, db_session)

    if not api_token:
        return None

    return api_token_user_from(api_token)


async def validate_backoffice_api_token(
    token: str,
    db_session: AsyncSession,
) -> Optional[BackofficeAPITokenUser]:
    """Validate a cross-org backoffice API token (lh_sa_...).

    Returns a BackofficeAPITokenUser principal on success, None otherwise.
    The principal's `id` is the token id (not a user id); code that needs
    the acting user must use `created_by_user_id`.
    """
    from src.services.api_tokens.backoffice_api_tokens import (
        validate_backoffice_token_for_auth,
    )

    api_token = await validate_backoffice_token_for_auth(token, db_session)
    if not api_token:
        return None

    # The token only carries its minter's authority: once that account is gone
    # or no longer a backoffice staff member, every token it minted stops working. Several
    # core paths allow these tokens outright, so this can't be left to the
    # require_backoffice dependency alone.
    from src.security.backoffice import is_user_backoffice_staff

    if not api_token.created_by_user_id or not await is_user_backoffice_staff(
        api_token.created_by_user_id, db_session
    ):
        return None

    return BackofficeAPITokenUser(
        id=api_token.id,
        user_uuid=api_token.token_uuid,
        username=f"backoffice_api_token_{api_token.name}",
        token_name=api_token.name,
        created_by_user_id=api_token.created_by_user_id,
    )
