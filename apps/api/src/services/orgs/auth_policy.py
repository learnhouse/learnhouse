"""Org-wide authentication-method policy + session isolation.

Two independent controls, both living in the org config blob (no migration):

* **allowed_auth_methods**: the set of sign-in methods a member may use to
  access this org. A session records *how* it was established (``amr``); if that
  method is not on the org's list, the member is refused and must sign in again
  with an allowed one. The default lists every method, i.e. no restriction.

* **allow_central_session_sharing**: whether a session established on the
  central apex (``learnhouse.io``) or for a *different* org may be used to reach
  this org directly. A session records which org it was minted for (``sorg``).
  When sharing is off, a member arriving with a foreign/central session is
  refused and must re-authenticate from this org. Default on = today's behavior.

Why per-org-access rather than at login: like the 2FA policy (see
``mfa_policy``), a user can belong to many orgs with different policies, so this
cannot be a login-time gate. It is evaluated per request against the session's
provenance, which is published on a contextvar by ``get_current_user``.

Fail-open: an evaluation error must never take down access. RBAC has already
run; this is an additional restriction, not the wall between a stranger and the
data.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlmodel.ext.asyncio.session import AsyncSession

from src.services.orgs.org_config_lookup import get_session_org_config
from src.security.session_context import (
    AUTH_METHOD_API_TOKEN,
    ORG_HELD_AUTH_METHODS,
    POLICY_AUTH_METHODS,
    SessionProvenance,
    get_session_provenance,
)

logger = logging.getLogger(__name__)

METHOD_NOT_ALLOWED_CODE = "AUTH_METHOD_NOT_ALLOWED"
SESSION_NOT_BOUND_CODE = "SESSION_NOT_BOUND_TO_ORG"

_ALL_METHODS = frozenset(POLICY_AUTH_METHODS)


def _legacy_session_within_grace(provenance: SessionProvenance) -> bool:
    """True while a session that records no auth method is still admitted.

    The deadline rides on the session itself, stamped the first time the session
    is rotated. A session old enough to predate that stamping has no deadline
    yet and is admitted; it acquires one within an access token's lifetime, so
    the exemption cannot outlive a single rotation.
    """
    expires = provenance.legacy_grace_expires
    if expires is None:
        return True
    try:
        return time.time() < int(expires)
    except (TypeError, ValueError):  # pragma: no cover - defensive against a hand-crafted claim
        return False


@dataclass
class OrgAuthPolicy:
    allowed_auth_methods: List[str] = field(default_factory=lambda: list(POLICY_AUTH_METHODS))
    allow_central_session_sharing: bool = True

    @property
    def method_restricted(self) -> bool:
        """True only when the org actually narrows the method set.

        An empty list is treated as unrestricted (a mis-save must not lock every
        method out), and a list covering all known methods is likewise a no-op.
        """
        allowed = set(self.allowed_auth_methods)
        return bool(allowed) and not _ALL_METHODS.issubset(allowed)


async def get_org_auth_policy(db_session: AsyncSession, org_id: int) -> OrgAuthPolicy:
    row = await get_session_org_config(db_session, org_id)
    if row is None or not isinstance(row.config, dict):
        return OrgAuthPolicy()

    security = (row.config.get("admin_toggles") or {}).get("security") or {}
    try:
        methods = security.get("allowed_auth_methods")
        if not isinstance(methods, list):
            methods = list(POLICY_AUTH_METHODS)
        # Keep only recognised methods; an unknown string can never widen access.
        methods = [m for m in methods if m in _ALL_METHODS]
        return OrgAuthPolicy(
            allowed_auth_methods=methods,
            allow_central_session_sharing=bool(
                security.get("allow_central_session_sharing", True)
            ),
        )
    except (TypeError, ValueError, AttributeError):
        logger.exception("Malformed auth-method config for org %s", org_id)
        return OrgAuthPolicy()


def _method_label(method: str) -> str:
    return {
        "password": "email and password",
        "magic_login": "a magic login link",
        "google": "Google",
        "sso": "single sign-on (SSO)",
    }.get(method, method)


async def evaluate_org_auth(
    db_session: AsyncSession, user_id: int, org_id: int
) -> Optional[Dict[str, Any]]:
    """Return a block descriptor when the current session may not access the org,
    else None. Memoized per db session (a page load runs many gates)."""
    cache = getattr(db_session, "_auth_policy_cache", None)
    if cache is None:
        db_session._auth_policy_cache = {}
        cache = db_session._auth_policy_cache
    key = (user_id, org_id)
    if key in cache:
        return cache[key]

    result: Optional[Dict[str, Any]] = None
    try:
        from src.security.impersonation import current_impersonation
        from src.security.backoffice import is_backoffice_staff_account

        impersonation = current_impersonation()
        if impersonation is not None and impersonation.target_user_id == user_id:
            # An impersonation: started by staff under their own
            # sign-in, so the org's sign-in method policy doesn't apply, but it
            # is held to the one org it was opened for, whatever the sharing
            # setting says.
            if impersonation.org_id != org_id:
                result = {"code": SESSION_NOT_BOUND_CODE}
        # Backoffice staff operate across tenants and must never be locked out of one
        # by that tenant's own policy. Their own session on an org page counts as
        # an ordinary user's for access (block_backoffice_org_bypass), so this reads
        # the account flag: the policy only refuses, it never grants anything.
        elif not await is_backoffice_staff_account(user_id, db_session):
            policy = await get_org_auth_policy(db_session, org_id)
            provenance = get_session_provenance() or SessionProvenance()
            # A session signed in on an org's custom domain went through a host
            # that org controls, so it is bound to that org even when the org
            # leaves session sharing on: sharing lets sessions in, it never lets
            # one org's session out into another org.
            domain_bound = provenance.custom_domain and provenance.org_id is not None
            # An LTI launch session is held to the org that registered the LMS
            # the same way: an LMS that org runs must never sign anyone in to
            # their other organizations. An embed session a host app minted
            # with the org's API token is held to that org for the same reason.
            # So is a session minted with an org API token: "not a member
            # elsewhere" is only checked when it is minted, and the account may
            # join another org while the session lives.
            domain_bound = domain_bound or (
                provenance.amr in (*ORG_HELD_AUTH_METHODS, AUTH_METHOD_API_TOKEN)
                and provenance.org_id is not None
            )

            # Fast path: default config (all methods, sharing on) is a pure no-op,
            # so unmodified orgs (and every existing test that never sets
            # provenance) are unaffected.
            if (
                policy.method_restricted
                or not policy.allow_central_session_sharing
                or domain_bound
            ):

                # Machine credentials carry their own org boundary
                # (_verify_api_token_org_boundary) and are exempt from the human
                # auth-method policy. Org tokens and the sessions they mint are
                # still bound to their org below; only backoffice tokens (no
                # org) are cross-org by design.
                is_api_token = provenance.amr == AUTH_METHOD_API_TOKEN
                cross_org_token = is_api_token and provenance.org_id is None
                # An LTI launch session is admitted by the org that registered
                # the LMS (sorg): registering the platform is that org's
                # opt-in. Anywhere else it is held to the policy like any
                # other session.
                # Embed sessions likewise: the org minted them with its own
                # API token.
                lti_home_org = (
                    provenance.amr in ORG_HELD_AUTH_METHODS and provenance.org_id == org_id
                )
                allowed = set(policy.allowed_auth_methods)
                # A session with no ``amr`` means "we don't know how this
                # user signed in", not "they used a forbidden method".
                # Treating unknown as a violation locked out every member
                # holding a session minted before this feature existed the
                # moment an admin unchecked a single method: they kept
                # seeing the org, but every authorized request 403'd.
                #
                # So a method-less session is admitted, but only until the
                # grace deadline carried on the session itself. It cannot be
                # indefinite: rotation copies the missing claim forward, so
                # these sessions never age out on their own and would
                # otherwise skip the policy for good. Past the deadline they
                # are refused like any other unapproved session, and signing
                # in again replaces them with a method-bearing session.
                #
                # A session that positively names a method outside the
                # allow-list is refused immediately, grace or not.
                if not is_api_token and not lti_home_org and policy.method_restricted and (
                    provenance.amr not in allowed
                    if provenance.amr is not None
                    else not _legacy_session_within_grace(provenance)
                ):
                    result = {
                        "code": METHOD_NOT_ALLOWED_CODE,
                        "allowed_methods": sorted(allowed),
                    }
                elif (
                    (not policy.allow_central_session_sharing or domain_bound)
                    and not cross_org_token
                    and provenance.org_id != org_id
                ):
                    result = {"code": SESSION_NOT_BOUND_CODE}
    except HTTPException:  # pragma: no cover - defensive: surface a policy 403 unchanged
        raise
    except Exception:
        logger.exception(
            "Auth-method policy evaluation failed for user %s in org %s; allowing through",
            user_id,
            org_id,
        )
        result = None

    cache[key] = result
    return result


def auth_policy_exception(block: Dict[str, Any]) -> HTTPException:
    if block["code"] == METHOD_NOT_ALLOWED_CODE:
        labels = ", ".join(_method_label(m) for m in block.get("allowed_methods", []))
        message = (
            "This organization requires you to sign in with "
            f"{labels or 'an approved method'}. Please sign in again from this "
            "organization using an allowed method."
        )
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": METHOD_NOT_ALLOWED_CODE,
                "message": message,
                "allowed_methods": block.get("allowed_methods", []),
            },
        )
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": SESSION_NOT_BOUND_CODE,
            "message": (
                "This organization does not accept sessions started elsewhere. "
                "Please sign in again from this organization's login page."
            ),
        },
    )


async def is_login_method_allowed(
    db_session: AsyncSession, org_id: Optional[int], method: str
) -> bool:
    """Whether ``method`` may be used to sign in *to* ``org_id``.

    ``org_id`` is None for the org-less apex login, which no single org's policy
    governs; that session is caught later by the per-request gate instead.
    """
    if org_id is None:
        return True
    try:
        policy = await get_org_auth_policy(db_session, org_id)
    except Exception:
        # Same fail-open contract as evaluate_org_auth: a policy read that blows
        # up must not become an outage on the login path.
        logger.exception("Auth-method policy read failed for org %s; allowing login", org_id)
        return True
    if not policy.method_restricted:
        return True
    return method in set(policy.allowed_auth_methods)


async def enforce_login_auth_method(
    db_session: AsyncSession, org_id: Optional[int], method: str
) -> None:
    """Refuse an org-scoped sign-in whose method the org does not accept.

    :func:`enforce_org_auth_policy` is what actually protects the org's data, but
    it only runs *after* a session exists. Letting a disallowed sign-in succeed
    and then refusing every page afterwards is indistinguishable from a broken
    product, so when the sign-in names an org we refuse it at the door, which is
    also what the login page renders.
    """
    if await is_login_method_allowed(db_session, org_id, method):
        return

    policy = await get_org_auth_policy(db_session, org_id)  # type: ignore[arg-type]
    allowed = sorted(set(policy.allowed_auth_methods))
    labels = ", ".join(_method_label(m) for m in allowed)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": METHOD_NOT_ALLOWED_CODE,
            "message": (
                f"This organization doesn't allow signing in with {_method_label(method)}. "
                f"Use {labels or 'an approved method'} instead."
            ),
            "allowed_methods": allowed,
        },
    )


async def viewer_for_org(db_session: AsyncSession, current_user: Any, org_id: int) -> Any:
    """``current_user``, or an anonymous viewer when the org's policy refuses
    their session (e.g. one bound to another org's custom domain).

    Listings and search shape their results instead of raising, so they read
    the org through this: a refused session sees what a visitor would."""
    from src.db.users import AnonymousUser, APITokenUser

    if isinstance(current_user, (AnonymousUser, APITokenUser)):
        return current_user
    user_id = getattr(current_user, "id", None)
    if not user_id:
        return current_user
    if await evaluate_org_auth(db_session, user_id, org_id) is not None:
        return AnonymousUser()
    return current_user


async def enforce_org_auth_policy(
    db_session: AsyncSession, user_id: int, org_id: int
) -> None:
    """Raise 403 if the current session may not access ``org_id`` under the org's
    auth-method / session-sharing policy."""
    block = await evaluate_org_auth(db_session, user_id, org_id)
    if block is not None:
        raise auth_policy_exception(block)
