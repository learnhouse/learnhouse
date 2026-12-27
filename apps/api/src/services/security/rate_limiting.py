"""
Redis-based rate limiting service for authentication endpoints.

Rate limits:
- Login: 30 attempts per 5 minutes per IP
- Signup: 10 attempts per hour per IP
- Verification resend: 5 attempts per 5 minutes per email
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import time
from contextvars import ContextVar
from typing import Literal, Optional, Tuple
from fastapi import HTTPException, Request
from src.core.redis import get_redis_client as _get_redis_pool_client


class RateLimitExceeded(Exception):
    """Exception raised when rate limit is exceeded."""
    def __init__(self, message: str, retry_after: int):
        self.message = message
        self.retry_after = retry_after
        super().__init__(self.message)


def get_redis_connection():
    """Get Redis connection from shared pool."""
    r = _get_redis_pool_client()
    if r is None:
        raise HTTPException(
            status_code=500,
            detail="Redis connection string not found",
        )
    return r


def _is_trusted_proxy(ip: str) -> bool:
    """Check if the direct connection IP is from a trusted local proxy."""
    try:
        addr = ipaddress.ip_address(ip)
        return addr.is_loopback or addr.is_private
    except ValueError:
        return False


def _trust_proxy_headers() -> bool:
    """LEARNHOUSE_SECURITY__TRUST_PROXY_HEADERS (default true)."""
    value = os.environ.get("LEARNHOUSE_SECURITY__TRUST_PROXY_HEADERS", "")
    return value.strip().lower() not in ("false", "0", "no", "off")


def _client_ip_from_headers(forwarded: Optional[str], real_ip: Optional[str]) -> Optional[str]:
    """The visitor's address in an X-Forwarded-For / X-Real-IP pair, if any."""
    if forwarded:
        # Walk from the right, skipping our own proxy hops
        for hop in reversed(forwarded.split(",")):
            hop = hop.strip()
            try:
                ipaddress.ip_address(hop)
            except ValueError:
                break
            if not _is_trusted_proxy(hop):
                return hop

    if real_ip:
        real_ip = real_ip.strip()
        try:
            ipaddress.ip_address(real_ip)
            return real_ip
        except ValueError:
            pass

    return None


# Set by the web app when it calls the API on a visitor's behalf (see
# apps/web/lib/auth/clientAddress.ts). A proxy between the two servers replaces
# X-Forwarded-For with the web server's own address but leaves this alone.
CLIENT_ADDRESS_HEADER = "X-LearnHouse-Client-Address"
_CLIENT_ADDRESS_KEY_CONTEXT = b"learnhouse/client-address/v1"
_CLIENT_ADDRESS_MAX_AGE_SECONDS = 5 * 60


def _signed_client_ip(request: Request) -> Optional[str]:
    """The visitor's address as vouched for by our own web server, or None.

    Anyone can send the header, so it only counts with a valid, recent
    signature made with the key the two servers share (CLOUD_INTERNAL_KEY).
    """
    secret = os.environ.get("CLOUD_INTERNAL_KEY", "")
    value = request.headers.get(CLIENT_ADDRESS_HEADER) if secret else None
    if not value:
        return None

    body, _, signature = value.partition(".")
    key = hmac.new(secret.encode(), _CLIENT_ADDRESS_KEY_CONTEXT, hashlib.sha256).digest()
    digest = hmac.new(key, body.encode(), hashlib.sha256).digest()
    expected = base64.urlsafe_b64encode(digest).rstrip(b"=")
    if not hmac.compare_digest(signature.encode(), expected):
        return None

    try:
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        age = time.time() - payload["iat"] / 1000
        if abs(age) > _CLIENT_ADDRESS_MAX_AGE_SECONDS:
            return None
        return _client_ip_from_headers(payload["forwardedFor"], payload["realIp"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def get_client_ip(request: Request) -> str:
    """
    Extract client IP from request, considering proxy headers.

    Only trusts X-Forwarded-For/X-Real-IP when the direct connection
    comes from a private/loopback address (i.e., a local reverse proxy), or
    when our own web server signed them.
    """
    # SECURITY: This trusts X-Forwarded-For only when the direct connection comes
    # from a private IP (assumed to be a trusted reverse proxy), and then only
    # the right-most entry that is not itself a trusted proxy: entries to the
    # left of that are client-supplied and trivially spoofable.
    # For self-hosted deployments without a reverse proxy, set
    # LEARNHOUSE_SECURITY__TRUST_PROXY_HEADERS=false to disable this. It turns the
    # signed copy off too: with no proxy in front, the web server only has
    # what the visitor sent.
    direct_ip = request.client.host if request.client else None

    if _trust_proxy_headers():
        signed_ip = _signed_client_ip(request)
        if signed_ip:
            return signed_ip

        # Only trust proxy headers if request comes from a local reverse proxy
        if direct_ip and _is_trusted_proxy(direct_ip):
            forwarded_ip = _client_ip_from_headers(
                request.headers.get("X-Forwarded-For"),
                request.headers.get("X-Real-IP"),
            )
            if forwarded_ip:
                return forwarded_ip

    # Fall back to direct client host
    if direct_ip:
        return direct_ip

    return "unknown"


def check_rate_limit(
    key: str,
    max_attempts: int,
    window_seconds: int,
    r=None
) -> Tuple[bool, int, int]:
    """
    Check if rate limit is exceeded for a given key.

    Args:
        key: Unique identifier for rate limiting (e.g., "login:192.168.1.1")
        max_attempts: Maximum number of attempts allowed
        window_seconds: Time window in seconds
        r: Optional Redis connection (creates new one if not provided)

    Returns:
        Tuple of (is_allowed, current_count, seconds_until_reset)
    """
    if r is None:
        r = get_redis_connection()

    rate_limit_key = f"rate_limit:{key}"

    # Get current count
    current_count = r.get(rate_limit_key)
    ttl = r.ttl(rate_limit_key)

    if current_count is None:
        # First attempt - set counter with expiry
        r.setex(rate_limit_key, window_seconds, 1)
        return True, 1, window_seconds

    current_count = int(current_count)

    if current_count >= max_attempts:
        # Rate limit exceeded
        return False, current_count, ttl if ttl > 0 else window_seconds

    # Increment counter atomically. If the key expired between the GET above
    # and this INCR, Redis recreates it WITHOUT a TTL, which would leave a
    # counter that never resets and permanently blocks the key. Re-assert the
    # expiry whenever the key has no TTL so the window always rolls over.
    new_count = r.incr(rate_limit_key)
    if new_count == 1 or ttl is None or ttl < 0:
        r.expire(rate_limit_key, window_seconds)
        ttl = window_seconds
    return True, new_count, ttl if ttl > 0 else window_seconds


def check_login_rate_limit(request: Request) -> Tuple[bool, int]:
    """
    Check login rate limit: 30 attempts per 5 minutes per IP.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    ip = get_client_ip(request)
    key = f"login:{ip}"

    is_allowed, count, retry_after = check_rate_limit(
        key=key,
        max_attempts=30,
        window_seconds=5 * 60  # 5 minutes
    )

    return is_allowed, retry_after


def check_signup_rate_limit(request: Request) -> Tuple[bool, int]:
    """
    Check signup rate limit: 10 attempts per hour per IP.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    ip = get_client_ip(request)
    key = f"signup:{ip}"

    is_allowed, count, retry_after = check_rate_limit(
        key=key,
        max_attempts=10,
        window_seconds=60 * 60  # 1 hour
    )

    return is_allowed, retry_after


def check_verification_resend_rate_limit(email: str) -> Tuple[bool, int]:
    """
    Check verification email resend rate limit: 5 attempts per 5 minutes per email.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    key = f"verify_resend:{email.lower()}"

    is_allowed, count, retry_after = check_rate_limit(
        key=key,
        max_attempts=5,
        window_seconds=5 * 60  # 5 minutes
    )

    return is_allowed, retry_after


def check_refresh_rate_limit(request: Request) -> Tuple[bool, int]:
    """
    Check token refresh rate limit: 600 attempts per minute per IP.

    This limit exists for DoS protection only, NOT for credential guessing:
    /auth/refresh requires an already-valid, server-signed refresh JWT, so
    there is nothing here an attacker can brute-force.

    The limit is keyed per IP, and schools/companies (LearnHouse's core
    audience) put hundreds of users behind a single NAT address. The previous
    60/minute ceiling was reached by a few dozen people signing in at the same
    time (start of a class, Monday morning), and every request over the line
    got a 429 that the frontend then treated as "your session is dead",
    logging out an entire site at once. Keep this generous; the real
    protections are the JWT signature, the revocation blocklist, and the
    one-time-use rotation.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    ip = get_client_ip(request)
    key = f"refresh:{ip}"

    is_allowed, count, retry_after = check_rate_limit(
        key=key,
        max_attempts=600,
        window_seconds=60  # 1 minute
    )

    return is_allowed, retry_after


def check_api_token_rate_limit(request: Request) -> Tuple[bool, int]:
    """
    Check API token creation/regeneration rate limit: 10 per hour per IP.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    ip = get_client_ip(request)
    key = f"api_token:{ip}"

    is_allowed, count, retry_after = check_rate_limit(
        key=key,
        max_attempts=10,
        window_seconds=60 * 60  # 1 hour
    )

    return is_allowed, retry_after


def check_password_reset_rate_limit(
    email: str, action: Literal["send", "change"] = "change"
) -> Tuple[bool, int]:
    """
    Check password reset rate limit: 5 attempts per 5 minutes per email.

    Sending and redeeming codes count separately, so someone flooding an
    address with reset emails cannot also lock its owner out of using one.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    key = f"password_reset:{action}:{email.lower()}"

    is_allowed, count, retry_after = check_rate_limit(
        key=key,
        max_attempts=5,
        window_seconds=5 * 60  # 5 minutes
    )

    return is_allowed, retry_after


def check_webhook_mutation_rate_limit(
    org_id: int,
    action: str = "create",
) -> Tuple[bool, int]:
    """
    Rate limit webhook endpoint creation/update/test at 20/hour per org.
    Webhook endpoints are a fan-out primitive, so without a ceiling a
    compromised admin can create hundreds and use ``/test`` as an outbound
    bandwidth amplifier.
    """
    key = f"webhook_{action}:{org_id}"
    is_allowed, _count, retry_after = check_rate_limit(
        key=key,
        max_attempts=20,
        window_seconds=60 * 60,  # 1 hour
    )
    return is_allowed, retry_after


def check_invite_acceptance_rate_limit(request: Request, org_id: int) -> Tuple[bool, int]:
    """
    Rate limit invite-code acceptance at 20 attempts / 15 minutes per IP+org.
    Deters brute-force against 8-char alphanumeric invite codes.
    """
    ip = get_client_ip(request)
    key = f"invite_accept:{org_id}:{ip}"
    is_allowed, _count, retry_after = check_rate_limit(
        key=key,
        max_attempts=20,
        window_seconds=15 * 60,
    )
    return is_allowed, retry_after


# Default ceiling for comma-split / list batch endpoints that loop with
# per-item DB or network work. Bounds a single request so one call cannot fan
# out unbounded work; sized generously so legitimate bulk actions still pass.
DEFAULT_MAX_BATCH_SIZE = 100


def enforce_batch_size_limit(
    count: int,
    label: str,
    max_size: int = DEFAULT_MAX_BATCH_SIZE,
) -> None:
    """Raise HTTP 400 (``BATCH_TOO_LARGE``) if ``count`` exceeds ``max_size``.

    Use on any endpoint that splits/loops caller-supplied batch input with
    per-item work, so a single request cannot be used as an amplification or
    DoS primitive. ``label`` names the unit (e.g. ``"users"``) for the error.
    """
    if count > max_size:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "BATCH_TOO_LARGE",
                "message": f"You can process at most {max_size} {label} at a time.",
                "max_batch_size": max_size,
            },
        )


# Invite tunables. Module-level so tests can monkeypatch without touching
# bucket semantics. The batch cap bounds a single request; the per-org and
# per-user windows bound sustained fan-out across requests.
INVITE_MAX_BATCH_SIZE = 25
INVITE_ORG_MAX_PER_DAY = 100
INVITE_USER_MAX_PER_DAY = 100
INVITE_RATE_LIMIT_WINDOW_SECONDS = 24 * 60 * 60


def _invite_buckets(org_id: int, user_id: int, trial_cap: Optional[int]) -> list[Tuple[str, int]]:
    """The ``(redis key, ceiling)`` pairs an invite send counts against. A new
    trial org gets the lower ceiling, plus a bucket for the person across all
    their trial orgs, so opening more trials doesn't raise it."""
    org_ceiling = INVITE_ORG_MAX_PER_DAY if trial_cap is None else min(trial_cap, INVITE_ORG_MAX_PER_DAY)
    buckets = [
        (f"rate_limit:invite_send:org:{org_id}", org_ceiling),
        (f"rate_limit:invite_send:user:{user_id}", INVITE_USER_MAX_PER_DAY),
    ]
    if trial_cap is not None:
        buckets.append((f"rate_limit:invite_send:trial_user:{user_id}", trial_cap))
    return buckets


def check_invite_rate_limit(
    org_id: int, user_id: int, count: int = 1, trial_cap: Optional[int] = None
) -> Tuple[bool, int]:
    """Per-org AND per-user daily rate limit for outbound invite emails.

    Invites relay attacker-controlled content to arbitrary addresses through
    the shared email sender, so an unbounded batch endpoint is a spam/phishing
    amplifier (and can exhaust the provider's daily quota, taking down all
    platform email). ``count`` reserves the given number of invites atomically
    so a single large batch cannot overshoot the window ceiling. ``trial_cap``
    is the lower daily ceiling of a new trial org (``trial_invite_cap``).

    Returns ``(is_allowed, retry_after_seconds)``; ``retry_after`` reflects
    whichever bucket denied the request.
    """
    r = get_redis_connection()
    buckets = _invite_buckets(org_id, user_id, trial_cap)
    for rate_key, ceiling in buckets:
        current = r.get(rate_key)
        current = int(current) if current is not None else 0
        if current + count > ceiling:
            ttl = r.ttl(rate_key)
            return False, ttl if ttl and ttl > 0 else INVITE_RATE_LIMIT_WINDOW_SECONDS
    # Reserve capacity in every bucket, asserting the window TTL on creation.
    for rate_key, _ceiling in buckets:
        new_val = r.incrby(rate_key, count)
        ttl = r.ttl(rate_key)
        if new_val == count or ttl is None or ttl < 0:
            r.expire(rate_key, INVITE_RATE_LIMIT_WINDOW_SECONDS)
    return True, INVITE_RATE_LIMIT_WINDOW_SECONDS


def release_invites(org_id: int, user_id: int, count: int = 1, trial_cap: Optional[int] = None) -> None:
    """Give back ``count`` reserved invites that were refused before sending."""
    r = get_redis_connection()
    for rate_key, _ceiling in _invite_buckets(org_id, user_id, trial_cap):
        # A window that just ended has nothing to give back.
        if int(r.get(rate_key) or 0) >= count:
            r.incrby(rate_key, -count)


def _invites_left(org_id: int, user_id: int, trial_cap: Optional[int]) -> int:
    """How many more invites could be sent right now."""
    r = get_redis_connection()
    return max(0, min(
        ceiling - int(r.get(rate_key) or 0)
        for rate_key, ceiling in _invite_buckets(org_id, user_id, trial_cap)
    ))


def enforce_invite_rate_limit(
    org_id: int, user_id: int, count: int = 1, trial_cap: Optional[int] = None
) -> None:
    """Raise HTTP 429 if sending ``count`` invites would exceed the per-org or
    per-user daily ceiling: ``TRIAL_INVITE_LIMIT`` for a new trial org
    (``trial_cap``), which says how many are left, else ``RATE_LIMITED``. The
    trial's answer offers a plan, so it is only given when a plan would help."""
    is_allowed, retry_after = check_invite_rate_limit(org_id, user_id, count, trial_cap)
    if is_allowed:
        return
    detail = {
        "code": "RATE_LIMITED",
        "message": "Invite limit reached. Please try again later.",
        "retry_after": retry_after,
    }
    if trial_cap is not None and count <= _invites_left(org_id, user_id, None):
        from src.services.security.account_age import FREE_TIER_MIN_AGE_DAYS

        left = _invites_left(org_id, user_id, trial_cap)
        detail = {
            "code": "TRIAL_INVITE_LIMIT",
            "message": (
                f"You can send {trial_cap} invitations a day during the first "
                f"{FREE_TIER_MIN_AGE_DAYS} days of a free trial, and you have {left} left "
                f"for now. Choose a plan to lift this limit."
            ),
            "retry_after": retry_after,
            "max_per_day": trial_cap,
            "remaining": left,
        }
    raise HTTPException(status_code=429, detail=detail, headers={"Retry-After": str(retry_after)})


def check_search_rate_limit(user_id: int) -> Tuple[bool, int]:
    """
    Rate limit search queries at 60/min per authenticated user. Search hits
    full-text indexes and scales poorly under sustained load from one session.
    """
    key = f"search:{user_id}"
    is_allowed, _count, retry_after = check_rate_limit(
        key=key,
        max_attempts=60,
        window_seconds=60,
    )
    return is_allowed, retry_after


def check_admin_user_provision_rate_limit(api_token_id: int) -> Tuple[bool, int]:
    """
    Rate limit admin-API user provisioning at 30/min per API token.

    Provisioning creates DB rows, increments member usage (billing-relevant),
    and fires webhooks/analytics. Without a cap, a leaked or buggy integration
    can fan out resource creation and exhaust limits for the org.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    key = f"admin_user_provision:{api_token_id}"
    is_allowed, _count, retry_after = check_rate_limit(
        key=key,
        max_attempts=30,
        window_seconds=60,
    )
    return is_allowed, retry_after


def check_admin_user_lookup_rate_limit(api_token_id: int) -> Tuple[bool, int]:
    """
    Rate limit admin-API user lookups by email at 60/min per API token.

    The endpoint returns 404 for "not in org" and 200 for "in org", which is
    useful to legitimate integrations but also a bulk-enumeration oracle if
    a token leaks. The cap limits blast radius.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    key = f"admin_user_lookup:{api_token_id}"
    is_allowed, _count, retry_after = check_rate_limit(
        key=key,
        max_attempts=60,
        window_seconds=60,  # 60/min per token
    )
    return is_allowed, retry_after


def check_email_verification_rate_limit(email: str) -> Tuple[bool, int]:
    """
    Check email verification rate limit: 5 attempts per 5 minutes per email.

    Returns:
        Tuple of (is_allowed, retry_after_seconds)
    """
    key = f"email_verify:{email.lower()}"

    is_allowed, count, retry_after = check_rate_limit(
        key=key,
        max_attempts=5,
        window_seconds=5 * 60  # 5 minutes
    )

    return is_allowed, retry_after


# AI endpoint rate-limit tunables. Exposed as module-level constants so tests
# can monkeypatch them without touching the bucket semantics.
AI_USER_MAX_REQUESTS_PER_MINUTE = 30
AI_ORG_MAX_REQUESTS_PER_MINUTE = 120
AI_RATE_LIMIT_WINDOW_SECONDS = 60

# (user_id, org_id) of the caller that last passed ``enforce_ai_rate_limit`` in
# this request. Every AI route calls it right before ``reserve_ai_credit``,
# which only receives the org; this lets the credit reservation apply
# per-user limits without threading the user through
# every call site. Request-scoped: each request runs in its own context.
ai_acting_user: ContextVar[Optional[Tuple[int, int]]] = ContextVar(
    "ai_acting_user", default=None
)


def check_ai_rate_limit(user_id: int, org_id: int) -> Tuple[bool, int]:
    """
    Per-user AND per-org sliding-window rate limit for AI endpoints.

    AI routes consume real model spend and provider capacity. Credits alone
    don't prevent a single authenticated user from saturating workers; they
    throttle spend, not concurrency. This guard enforces both a per-user
    ceiling (to stop a single actor from exhausting capacity) and a per-org
    ceiling (to protect multi-tenant fairness).

    Returns:
        Tuple of (is_allowed, retry_after_seconds). ``retry_after`` reflects
        whichever bucket denied the request, so the client's Retry-After
        header is always honoured.
    """
    user_allowed, _user_count, user_retry = check_rate_limit(
        key=f"ai:user:{user_id}",
        max_attempts=AI_USER_MAX_REQUESTS_PER_MINUTE,
        window_seconds=AI_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not user_allowed:
        return False, user_retry

    org_allowed, _org_count, org_retry = check_rate_limit(
        key=f"ai:org:{org_id}",
        max_attempts=AI_ORG_MAX_REQUESTS_PER_MINUTE,
        window_seconds=AI_RATE_LIMIT_WINDOW_SECONDS,
    )
    if not org_allowed:
        return False, org_retry

    return True, AI_RATE_LIMIT_WINDOW_SECONDS


def enforce_ai_rate_limit(user_id: int, org_id: int) -> None:
    """
    Raise HTTP 429 with a Retry-After header if the per-user OR per-org AI
    rate limit is exceeded. Uses the existing rate-limit error envelope
    ({"code":"RATE_LIMITED","message":...,"retry_after":...}) so the
    frontend can reuse its existing 429 handler without any change.
    """
    is_allowed, retry_after = check_ai_rate_limit(user_id, org_id)
    if user_id and org_id:
        ai_acting_user.set((int(user_id), int(org_id)))
    if not is_allowed:
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many AI requests. Please slow down.",
                "retry_after": retry_after,
            },
            headers={"Retry-After": str(retry_after)},
        )


def increment_rate_limit(key: str, window_seconds: int) -> None:
    """
    Increment a rate limit counter for tracking purposes.
    Used when we want to count an action without checking.
    """
    r = get_redis_connection()
    rate_limit_key = f"rate_limit:{key}"

    if r.exists(rate_limit_key):
        r.incr(rate_limit_key)
    else:
        r.setex(rate_limit_key, window_seconds, 1)
