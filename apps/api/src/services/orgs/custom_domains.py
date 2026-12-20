import asyncio
import hashlib
import hmac
import os
import re
import ssl
import socket
import secrets
import logging
from typing import List, Optional, Tuple
from uuid import uuid4
from datetime import datetime, timedelta
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from fastapi import HTTPException, Request, status

from src.core.ee_hooks import audit_event
from src.db.custom_domains import (
    CustomDomain,
    CustomDomainCreate,
    CustomDomainRead,
    CustomDomainVerificationInfo,
    CustomDomainResolveResponse,
)
from src.db.organizations import Organization
from src.db.users import PublicUser, AnonymousUser, APITokenUser
from src.security.auth import resolve_acting_user_id
from src.security.rbac.rbac import authorization_verify_if_user_is_anon
from src.security.org_auth import require_org_membership, require_org_role_permission
from src.services.utils.ssrf_guard import (
    SSRFBlockedError,
    connect_validated,
    resolve_and_validate_url,
)

logger = logging.getLogger(__name__)

# Reserved domains that cannot be used as custom domains
RESERVED_DOMAIN_PATTERNS = [
    r'.*\.learnhouse\.io$',
    r'.*\.learnhouse\.app$',
    r'^learnhouse\.io$',
    r'^learnhouse\.app$',
    r'^localhost$',
    r'^127\.0\.0\.1$',
]

# Learnhouse domain for CNAME instructions
LEARNHOUSE_DOMAIN = os.getenv('LEARNHOUSE_DOMAIN', 'learnhouse.io')


def generate_verification_token() -> str:
    """Generate a secure random verification token."""
    return secrets.token_urlsafe(32)


def is_valid_domain(domain: str) -> bool:
    """Validate domain format."""
    # Domain regex pattern
    pattern = r'^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,}$'
    return bool(re.match(pattern, domain))


def is_reserved_domain(domain: str) -> bool:
    """Check if domain matches any reserved patterns."""
    for pattern in RESERVED_DOMAIN_PATTERNS:
        if re.match(pattern, domain.lower()):
            return True
    return False


def is_own_agency_subdomain(domain: str, org_slug: str) -> bool:
    """True only if `domain` is THIS org's own slug host under the agency apex.

    In agency (multi-tenant) deployments the whole `*.{LEARNHOUSE_DOMAIN}` space
    is under the operator's control (wildcard DNS + wildcard TLS served by Caddy
    via DNS-01). That proves the *operator* controls the namespace; it does NOT
    prove a given org owns an arbitrary label within it. Only `{slug}.{apex}` is
    provably this org's, so we auto-verify exactly that host and nothing else:
    the bare apex and every other label (including other orgs' slugs) must still
    go through the DNS TXT proof-of-ownership flow. Without this restriction any
    tenant admin could claim another org's subdomain (or the apex) and hijack
    its routing.

    Guarded so we never auto-verify when no real agency domain is configured
    (the default/dev values), which would otherwise be unsafe.
    """
    base = (LEARNHOUSE_DOMAIN or "").lower().strip().split(":")[0]
    if not base or base in ("learnhouse.io", "localhost"):
        return False
    slug = (org_slug or "").lower().strip()
    if not slug:
        return False
    domain = domain.lower().strip().split(":")[0]
    return domain == f"{slug}.{base}"


def _get_subdomain_prefix(domain: str) -> str:
    """
    Extract the subdomain prefix from a domain.
    e.g. 'learn.contribhub.com' -> 'learn'
         'docs.learn.contribhub.com' -> 'docs.learn'
         'contribhub.com' -> ''
    """
    parts = domain.split('.')
    if len(parts) <= 2:
        return ''
    return '.'.join(parts[:-2])


def get_verification_instructions(domain: str, token: str, org_slug: str) -> CustomDomainVerificationInfo:
    """Generate DNS verification instructions for a domain."""
    subdomain = _get_subdomain_prefix(domain)

    if subdomain:
        txt_record_host = f"_learnhouse-verification.{subdomain}"
        cname_record_host = subdomain
    else:
        txt_record_host = "_learnhouse-verification"
        cname_record_host = "@"

    txt_record_value = f"learnhouse-verify={token}"
    cname_record_value = f"{org_slug}.{LEARNHOUSE_DOMAIN}"

    instructions = f"""
To verify your domain, add the following DNS records at your domain provider:

1. TXT Record (for verification):
   Host: {txt_record_host}
   Value: {txt_record_value}

2. CNAME Record (for routing):
   Host: {cname_record_host}
   Value: {cname_record_value}

After adding these records, click "Verify" to complete the setup.
DNS propagation may take up to 48 hours, but usually completes within a few minutes.
"""

    return CustomDomainVerificationInfo(
        domain=domain,
        status="pending",
        txt_record_host=txt_record_host,
        txt_record_value=txt_record_value,
        cname_record_host=cname_record_host,
        cname_record_value=cname_record_value,
        instructions=instructions.strip(),
    )


async def verify_domain_dns(domain: CustomDomain, db_session: AsyncSession, org_slug: str) -> Tuple[bool, str]:
    """
    Verify DNS configuration for a custom domain.
    Returns (success, message) tuple.
    """
    # Development mode bypass
    if os.getenv('LEARNHOUSE_CUSTOM_DOMAIN_DEV_MODE') == 'true':
        logger.warning(f"DEV MODE: Skipping DNS verification for {domain.domain}")
        domain.status = "verified"
        domain.verified_at = str(datetime.now())
        domain.last_check_at = str(datetime.now())
        domain.check_error = None
        db_session.add(domain)
        await db_session.commit()
        return True, "Verified (dev mode)"

    # This org's own slug host under the agency apex is provably theirs (wildcard
    # DNS+TLS), so there's nothing to prove via a DNS TXT record; verify it now.
    # Any other label still has to go through the TXT flow below.
    if is_own_agency_subdomain(domain.domain, org_slug):
        logger.info(f"Auto-verifying {domain.domain} (own slug host under agency domain {LEARNHOUSE_DOMAIN})")
        domain.status = "verified"
        domain.verified_at = str(datetime.now())
        domain.last_check_at = str(datetime.now())
        domain.check_error = None
        db_session.add(domain)
        await db_session.commit()
        return True, "Verified automatically (subdomain of your agency domain)"

    try:
        import dns.resolver

        # Check TXT record
        txt_host = f"_learnhouse-verification.{domain.domain}"
        expected_txt = f"learnhouse-verify={domain.verification_token}"

        try:
            txt_answers = dns.resolver.resolve(txt_host, 'TXT')
            txt_found = False
            for rdata in txt_answers:
                txt_value = str(rdata).strip('"')
                if txt_value == expected_txt:
                    txt_found = True
                    break

            if not txt_found:
                domain.status = "pending"
                domain.last_check_at = str(datetime.now())
                domain.check_error = "TXT record found but value doesn't match"
                db_session.add(domain)
                await db_session.commit()
                return False, "TXT record found but value doesn't match expected value"

        except dns.resolver.NXDOMAIN:
            domain.status = "pending"
            domain.last_check_at = str(datetime.now())
            domain.check_error = "TXT record not found"
            db_session.add(domain)
            await db_session.commit()
            return False, "TXT record not found. Please add the verification TXT record and try again."
        except dns.resolver.NoAnswer:
            domain.status = "pending"
            domain.last_check_at = str(datetime.now())
            domain.check_error = "TXT record not found (no answer)"
            db_session.add(domain)
            await db_session.commit()
            return False, "TXT record not found. Please add the verification TXT record and try again."

        # TXT record verified - mark domain as verified
        domain.status = "verified"
        domain.verified_at = str(datetime.now())
        domain.last_check_at = str(datetime.now())
        domain.check_error = None
        db_session.add(domain)
        await db_session.commit()

        return True, "Domain verified successfully"

    except ImportError:
        logger.error("dnspython not installed. Please install it with: pip install dnspython")
        domain.status = "pending"
        domain.last_check_at = str(datetime.now())
        domain.check_error = "DNS verification unavailable"
        db_session.add(domain)
        await db_session.commit()
        return False, "DNS verification is temporarily unavailable. Please try again later."
    except Exception as e:
        logger.error(f"DNS verification error for {domain.domain}: {str(e)}")
        domain.status = "pending"
        domain.last_check_at = str(datetime.now())
        domain.check_error = str(e)
        db_session.add(domain)
        await db_session.commit()
        return False, f"DNS verification failed: {str(e)}"


# How long an unverified claim holds a domain against other organizations.
UNVERIFIED_CLAIM_TTL = timedelta(days=7)


def _is_unverified_foreign_claim(existing: Optional[CustomDomain], org_id: int) -> bool:
    """True for another org's claim that was never verified."""
    return bool(
        existing
        and existing.org_id != org_id
        and not existing.verified_at
        and existing.status not in ("verified", "active")
    )


def _is_abandoned_claim(existing: CustomDomain, org_id: int) -> bool:
    """True for another org's claim that was never verified and has gone stale."""
    if existing.org_id == org_id or existing.verified_at or existing.status in ("verified", "active"):
        return False
    try:
        created = datetime.fromisoformat(existing.creation_date)
    except (TypeError, ValueError):
        return False
    return datetime.now() - created > UNVERIFIED_CLAIM_TTL


def takeover_verification_token(domain: str, org_id: int) -> str:
    """The TXT token an org publishes to take over another org's unverified
    claim. Derived (not stored) so the claimant can learn it without holding
    the domain row, and bound to that org so it proves nothing for anyone else."""
    from src.security.security import SECRET_KEY

    digest = hmac.new(
        SECRET_KEY.encode(), f"domain-takeover:{org_id}:{domain}".encode(), hashlib.sha256
    ).hexdigest()
    return digest[:43]


def _txt_record_present(domain: str, token: str) -> bool:
    """Whether the verification TXT record for ``token`` is published on ``domain``."""
    try:
        import dns.resolver

        answers = dns.resolver.resolve(f"_learnhouse-verification.{domain}", "TXT")
    except Exception:
        return False
    expected = f"learnhouse-verify={token}"
    return any(str(rdata).strip('"') == expected for rdata in answers)


async def _can_manage_domains(acting_user_id: int, org_id: int, db_session: AsyncSession) -> bool:
    """Whether the caller holds the right that manages the org's domains."""
    try:
        await require_org_role_permission(
            acting_user_id, org_id, db_session, "organizations", "action_update"
        )
    except HTTPException:
        return False
    return True


def _domain_read(domain: CustomDomain, can_manage: bool) -> CustomDomainRead:
    """The verification token is a DNS ownership secret for the org's admins;
    other members see the domain without it."""
    data = domain.model_dump()
    if not can_manage:
        data["verification_token"] = ""
    return CustomDomainRead(**data)


async def add_custom_domain(
    request: Request,
    db_session: AsyncSession,
    domain_data: CustomDomainCreate,
    org_id: int,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> CustomDomainRead:
    """Add a new custom domain for an organization."""
    # The demo is shared and its content resets hourly. Letting a visitor point
    # DNS at it means free hosting on someone else's domain and a support
    # ticket when the content they attached it to is put back.
    from src.services.demo.guards import require_not_demo_org

    await require_not_demo_org(org_id, db_session)

    acting_user_id = resolve_acting_user_id(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(acting_user_id)

    # VERIFICATION 2: Check if the organization exists
    statement = select(Organization).where(Organization.id == org_id)
    organization = (await db_session.execute(statement)).scalars().first()

    if not organization:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    # VERIFICATION 3+4: Membership + organizations.update (backoffice staff bypass).
    # Routing the org's traffic is not everyday editing for Maintainers.
    await require_org_role_permission(
        acting_user_id, org_id, db_session, "organizations", "action_update"
    )

    # VERIFICATION 4b: Free-tier abuse gate. Custom domains are an unenforced,
    # unlimited surface and a phishing/brand-impersonation amplifier, so a
    # free org (and the acting user) must be at least FREE_TIER_MIN_AGE_DAYS
    # old before attaching one. Paid orgs are exempt.
    from src.services.security.account_age import enforce_free_tier_age_gate

    await enforce_free_tier_age_gate(
        org_id, acting_user_id, db_session, action="add a custom domain"
    )

    # VERIFICATION 5: Validate domain format
    domain = domain_data.domain.lower().strip()

    # Remove protocol if present
    if domain.startswith('http://'):
        domain = domain[7:]
    if domain.startswith('https://'):
        domain = domain[8:]

    # Remove trailing slash and path
    domain = domain.split('/')[0]

    if not is_valid_domain(domain):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid domain format. Please enter a valid domain (e.g., learn.mycompany.com)",
        )

    # VERIFICATION 6: Check if domain is reserved
    if is_reserved_domain(domain):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This domain is reserved and cannot be used as a custom domain",
        )

    # VERIFICATION 7: Check if domain is already registered
    statement = select(CustomDomain).where(CustomDomain.domain == domain)
    existing_domain = (await db_session.execute(statement)).scalars().first()

    takeover_verified = False
    if existing_domain and _is_abandoned_claim(existing_domain, org_id):
        # A claim nobody ever proved with DNS can't hold the domain forever,
        # or anyone could squat a domain before its real owner signs up. The
        # new claimant still has to pass the TXT check to get any traffic.
        logger.info(f"Releasing stale unverified claim on {domain} (org {existing_domain.org_id})")
        await db_session.delete(existing_domain)
        await db_session.flush()
        existing_domain = None
    elif _is_unverified_foreign_claim(existing_domain, org_id):
        # The age rule alone can be reset by deleting and re-adding the claim,
        # so DNS proof wins outright: whoever publishes their own TXT record
        # takes over an unverified claim of any age. Verified claims stay put.
        takeover_token = takeover_verification_token(domain, org_id)
        if not await asyncio.to_thread(_txt_record_present, domain, takeover_token):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This domain is already claimed by another organization but not yet "
                    "verified. To prove you own it, add a TXT record at "
                    f"_learnhouse-verification.{domain} with the value "
                    f"learnhouse-verify={takeover_token}, then add the domain again."
                ),
            )
        logger.info(f"DNS-proven takeover of unverified claim on {domain} (org {existing_domain.org_id})")
        await db_session.delete(existing_domain)
        await db_session.flush()
        existing_domain = None
        takeover_verified = True

    if existing_domain:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This domain is already registered",
        )

    # Create the custom domain.
    # Subdomains of the agency's own domain are already under operator control
    # (wildcard DNS + wildcard TLS), so skip the manual DNS TXT step and mark
    # them verified right away.
    now = str(datetime.now())
    verification_token = (
        takeover_verification_token(domain, org_id)
        if takeover_verified
        else generate_verification_token()
    )
    auto_verified = takeover_verified or is_own_agency_subdomain(domain, organization.slug)

    custom_domain = CustomDomain(
        domain_uuid=f"domain_{uuid4()}",
        domain=domain,
        org_id=org_id,
        status="verified" if auto_verified else "pending",
        verification_token=verification_token,
        verified_at=now if auto_verified else None,
        primary=False,
        creation_date=now,
        update_date=now,
    )
    if auto_verified:
        logger.info(f"Auto-verified {domain} on add (subdomain of agency domain {LEARNHOUSE_DOMAIN})")

    db_session.add(custom_domain)
    await db_session.commit()
    await db_session.refresh(custom_domain)
    audit_event(
        request, action="org.domain.added", org_id=org_id, actor=current_user,
        target_type="domain", target_id=custom_domain.domain_uuid, target_name=custom_domain.domain,
        details={"status": custom_domain.status},
    )

    return CustomDomainRead(**custom_domain.model_dump())


async def list_custom_domains(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> List[CustomDomainRead]:
    """List all custom domains for an organization."""
    acting_user_id = resolve_acting_user_id(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(acting_user_id)

    # VERIFICATION 2: Check if the organization exists
    statement = select(Organization).where(Organization.id == org_id)
    organization = (await db_session.execute(statement)).scalars().first()

    if not organization:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    # VERIFICATION 3: Membership (backoffice staff bypass)
    await require_org_membership(acting_user_id, org_id, db_session)

    # Get all custom domains for the organization
    statement = select(CustomDomain).where(
        CustomDomain.org_id == org_id
    ).order_by(CustomDomain.creation_date.desc())  # type: ignore

    domains = (await db_session.execute(statement)).scalars().all()

    can_manage = await _can_manage_domains(acting_user_id, org_id, db_session)
    return [_domain_read(domain, can_manage) for domain in domains]


async def get_custom_domain(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    domain_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> CustomDomainRead:
    """Get a specific custom domain by UUID."""
    acting_user_id = resolve_acting_user_id(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(acting_user_id)

    # VERIFICATION 2: Membership (backoffice staff bypass)
    await require_org_membership(acting_user_id, org_id, db_session)

    # Get the custom domain
    statement = select(CustomDomain).where(
        CustomDomain.domain_uuid == domain_uuid,
        CustomDomain.org_id == org_id
    )
    domain = (await db_session.execute(statement)).scalars().first()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom domain not found",
        )

    can_manage = await _can_manage_domains(acting_user_id, org_id, db_session)
    return _domain_read(domain, can_manage)


async def get_domain_verification_info(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    domain_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> CustomDomainVerificationInfo:
    """Get DNS verification instructions for a custom domain."""
    acting_user_id = resolve_acting_user_id(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(acting_user_id)

    # VERIFICATION 2: Membership (backoffice staff bypass)
    await require_org_membership(acting_user_id, org_id, db_session)

    # Get the organization for the slug
    statement = select(Organization).where(Organization.id == org_id)
    organization = (await db_session.execute(statement)).scalars().first()

    if not organization:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    # VERIFICATION 3: The TXT value is the domain's ownership secret, so the
    # instructions are for whoever manages the org's domains.
    if not await _can_manage_domains(acting_user_id, org_id, db_session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization administrators can view domain verification details",
        )

    # Get the custom domain
    statement = select(CustomDomain).where(
        CustomDomain.domain_uuid == domain_uuid,
        CustomDomain.org_id == org_id
    )
    domain = (await db_session.execute(statement)).scalars().first()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom domain not found",
        )

    info = get_verification_instructions(domain.domain, domain.verification_token, organization.slug)
    info.status = domain.status
    return info


async def verify_custom_domain(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    domain_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> dict:
    """Verify DNS configuration for a custom domain."""
    acting_user_id = resolve_acting_user_id(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(acting_user_id)

    # VERIFICATION 2: Membership + organizations.update (backoffice staff bypass)
    await require_org_role_permission(
        acting_user_id, org_id, db_session, "organizations", "action_update"
    )

    # Get the organization for the slug
    statement = select(Organization).where(Organization.id == org_id)
    organization = (await db_session.execute(statement)).scalars().first()

    if not organization:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found",
        )

    # Get the custom domain
    statement = select(CustomDomain).where(
        CustomDomain.domain_uuid == domain_uuid,
        CustomDomain.org_id == org_id
    )
    domain = (await db_session.execute(statement)).scalars().first()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom domain not found",
        )

    # Verify DNS
    success, message = await verify_domain_dns(domain, db_session, organization.slug)

    audit_event(
        request, action="org.domain.verified" if success else "org.domain.verify_failed", org_id=org_id,
        actor=current_user, target_type="domain", target_id=domain.domain_uuid, target_name=domain.domain,
        outcome="success" if success else "failed", reason=None if success else str(message)[:200],
    )
    if success:
        return {"success": True, "message": message, "status": domain.status}
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=message,
        )


async def delete_custom_domain(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    domain_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> dict:
    """Delete a custom domain."""
    acting_user_id = resolve_acting_user_id(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(acting_user_id)

    # VERIFICATION 2: Membership + organizations.update (backoffice staff bypass)
    await require_org_role_permission(
        acting_user_id, org_id, db_session, "organizations", "action_update"
    )

    # Get the custom domain
    statement = select(CustomDomain).where(
        CustomDomain.domain_uuid == domain_uuid,
        CustomDomain.org_id == org_id
    )
    domain = (await db_session.execute(statement)).scalars().first()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom domain not found",
        )

    # Delete the domain
    removed = (domain.domain_uuid, domain.domain)
    await db_session.delete(domain)
    await db_session.commit()
    audit_event(
        request, action="org.domain.removed", org_id=org_id, actor=current_user,
        target_type="domain", target_id=removed[0], target_name=removed[1],
    )

    return {"message": "Custom domain deleted successfully"}


async def list_all_verified_domains(
    db_session: AsyncSession,
) -> List[dict]:
    """
    List all verified custom domains across all organizations.
    Used internally by the domain sync controller for Kubernetes ingress provisioning.
    """
    statement = select(CustomDomain).where(
        CustomDomain.status == "verified"
    )
    domains = (await db_session.execute(statement)).scalars().all()
    return [{"domain": d.domain, "org_id": d.org_id, "domain_uuid": d.domain_uuid} for d in domains]


async def check_domain_ssl_status(
    request: Request,
    db_session: AsyncSession,
    org_id: int,
    domain_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser,
) -> dict:
    """Check SSL certificate status for a custom domain by attempting a TLS handshake."""
    acting_user_id = resolve_acting_user_id(current_user)
    # VERIFICATION 1: User must be authenticated
    await authorization_verify_if_user_is_anon(acting_user_id)

    # VERIFICATION 2: Membership (backoffice staff bypass)
    await require_org_membership(acting_user_id, org_id, db_session)

    # Get the custom domain
    statement = select(CustomDomain).where(
        CustomDomain.domain_uuid == domain_uuid,
        CustomDomain.org_id == org_id
    )
    domain = (await db_session.execute(statement)).scalars().first()

    if not domain:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Custom domain not found",
        )

    # Only check SSL for verified domains
    if domain.status != "verified":
        return {
            "has_ssl": False,
            "status": "pending_verification",
            "message": "Domain must be verified before SSL can be provisioned.",
        }

    # SECURITY: resolve the domain and reject private / link-local / loopback
    # addresses before opening a TCP connection. Without this, an admin can
    # register (and then verify DNS via control over the target) a custom
    # domain that points at 169.254.169.254 or 127.0.0.1 and probe internal
    # services via this endpoint's response-differential timing.
    try:
        resolve_and_validate_url(f"https://{domain.domain}")
    except SSRFBlockedError as exc:
        logger.warning("SSL probe refused for %s: %s", domain.domain, exc)
        return {
            "has_ssl": False,
            "status": "invalid",
            "message": "Domain resolves to a non-public address and cannot be checked.",
        }

    # Attempt TLS handshake
    try:
        context = ssl.create_default_context()
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        # Connect to the address that passed the guard, not a fresh lookup
        with connect_validated(domain.domain, 443, timeout=5) as sock:
            with context.wrap_socket(sock, server_hostname=domain.domain) as ssock:
                cert = ssock.getpeercert()
                not_after = cert.get("notAfter", "")
                issuer_parts = cert.get("issuer", ())
                issuer_cn = ""
                for rdn in issuer_parts:
                    for attr in rdn:
                        if attr[0] == "commonName":
                            issuer_cn = attr[1]

                return {
                    "has_ssl": True,
                    "status": "active",
                    "message": "SSL certificate is active.",
                    "expires": not_after,
                    "issuer": issuer_cn,
                }
    except ssl.SSLCertVerificationError as e:
        return {
            "has_ssl": False,
            "status": "invalid",
            "message": f"SSL certificate exists but is invalid: {str(e)}",
        }
    except (socket.timeout, socket.gaierror, ConnectionRefusedError, OSError):
        return {
            "has_ssl": False,
            "status": "provisioning",
            "message": "SSL certificate is being provisioned. This usually takes a few minutes after domain verification.",
        }
    except Exception as e:
        logger.error(f"SSL check error for {domain.domain}: {str(e)}")
        return {
            "has_ssl": False,
            "status": "unknown",
            "message": "Could not determine SSL status.",
        }


# Live "does this verified domain still point at us" results, keyed by
# (domain, org_slug). Verification is a one-time TXT proof, so a tenant can
# verify a domain and later repoint its DNS at their own server; anything that
# hands credentials (OAuth codes, emailed reset/magic links) to a custom domain
# must re-check this first.
_POINTS_AT_PLATFORM_CACHE: dict[tuple[str, str], tuple[bool, float]] = {}
_POINTS_AT_PLATFORM_TTL_SECONDS = 300.0
_POINTS_AT_PLATFORM_CACHE_MAX = 2048
_DNS_LIFETIME_SECONDS = 3.0


def _normalize_host(value: str) -> str:
    return (value or "").strip().lower().rstrip(".").split(":")[0]


def _dns_records(name: str, rdtype: str) -> set:
    """Records of ``rdtype`` for ``name``; empty when the name has none.

    Any other resolver failure (timeout, SERVFAIL) propagates so the caller
    fails closed instead of treating it as "no record".
    """
    import dns.resolver

    try:
        answers = dns.resolver.resolve(name, rdtype, lifetime=_DNS_LIFETIME_SECONDS)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return set()
    if rdtype == "CNAME":
        return {_normalize_host(str(r.target)) for r in answers}
    return {str(r.address) for r in answers}


def _addresses(name: str) -> set:
    return _dns_records(name, "A") | _dns_records(name, "AAAA")


def _check_points_at_platform(domain: str, org_slug: str) -> bool:
    base = _normalize_host(LEARNHOUSE_DOMAIN)
    if not base or not domain:
        return False
    slug_host = f"{org_slug}.{base}" if org_slug else ""
    if domain == base or domain.endswith(f".{base}"):
        # Platform-owned namespace (wildcard DNS): always served by us.
        return True

    cnames = _dns_records(domain, "CNAME")
    for target in cnames:
        if target == slug_host or target == base or target.endswith(f".{base}"):
            return True

    # Apex domains can't CNAME (ALIAS/flattening, or plain A records): require
    # the resolved addresses to overlap with the platform's.
    domain_ips = _addresses(domain)
    if not domain_ips:
        return False
    platform_ips = _addresses(base)
    if slug_host:
        platform_ips |= _addresses(slug_host)
    return bool(domain_ips & platform_ips)


def domain_points_at_platform(domain: str, org_slug: str = "") -> bool:
    """True when ``domain``'s live DNS still routes to this platform.

    Accepts a CNAME to ``{org_slug}.{LEARNHOUSE_DOMAIN}`` (or anything under the
    platform domain), else A/AAAA overlap with the platform's addresses. Fails
    closed on any DNS error. Results are cached for a few minutes. Blocking;
    async callers use ``custom_domain_points_at_platform``.
    """
    import time

    domain = _normalize_host(domain)
    org_slug = (org_slug or "").strip().lower()
    if os.getenv("LEARNHOUSE_CUSTOM_DOMAIN_DEV_MODE") == "true":
        return True

    key = (domain, org_slug)
    now = time.monotonic()
    cached = _POINTS_AT_PLATFORM_CACHE.get(key)
    if cached and cached[1] > now:
        return cached[0]

    try:
        ok = _check_points_at_platform(domain, org_slug)
    except Exception as e:
        logger.warning("Live DNS check failed for custom domain %s: %s", domain, e)
        ok = False

    if len(_POINTS_AT_PLATFORM_CACHE) >= _POINTS_AT_PLATFORM_CACHE_MAX:
        _POINTS_AT_PLATFORM_CACHE.clear()
    _POINTS_AT_PLATFORM_CACHE[key] = (ok, now + _POINTS_AT_PLATFORM_TTL_SECONDS)
    return ok


async def custom_domain_points_at_platform(domain: str, org_slug: str = "") -> bool:
    import asyncio

    return await asyncio.to_thread(domain_points_at_platform, domain, org_slug)


async def _org_plan_includes_custom_domains(org_id: int, db_session: AsyncSession) -> bool:
    """Stop routing a domain once the org's plan no longer includes it.

    Same plan level as the management routes (router.py). A plan lookup that
    errors for any reason other than a definite "not entitled" serves the
    domain: a transient DB/config hiccup must not take a paying org offline,
    and the domain was verified while the org was entitled.
    """
    from src.security.features_utils.plan_check import check_org_plan

    try:
        await check_org_plan(org_id, "pro", "Custom Domains", db_session, feature="custom_domains")
    except HTTPException as exc:
        return exc.status_code != status.HTTP_403_FORBIDDEN
    except Exception:
        logger.warning("Plan lookup failed for custom domain of org %s", org_id, exc_info=True)
    return True


async def resolve_org_by_domain(
    db_session: AsyncSession,
    domain: str,
    for_auth: bool = False,
) -> Optional[CustomDomainResolveResponse]:
    """
    Resolve an organization by custom domain.
    This is a public endpoint that doesn't require authentication.

    ``for_auth`` additionally requires the domain's live DNS to still point at
    the platform, for callers about to hand it credentials (OAuth code bounce).
    """
    # Normalize domain
    domain = domain.lower().strip()

    from src.db.organization_config import OrganizationConfig
    from src.services.orgs.org_config_lookup import remember_org_config

    # The verified domain with its organization and config, in one query: a
    # domain whose organization is gone resolves to nothing.
    statement = (
        select(Organization, OrganizationConfig)
        .join(CustomDomain, CustomDomain.org_id == Organization.id)
        .outerjoin(OrganizationConfig, OrganizationConfig.org_id == Organization.id)
        .where(CustomDomain.domain == domain, CustomDomain.status == "verified")
    )
    row = (await db_session.execute(statement)).first()

    if not row:
        return None

    organization, config = row
    # The plan check below reads the config: hand it the row just loaded.
    remember_org_config(db_session, organization.id, config)

    if not await _org_plan_includes_custom_domains(organization.id, db_session):
        return None

    if for_auth and not await custom_domain_points_at_platform(domain, organization.slug):
        return None

    return CustomDomainResolveResponse(
        org_id=organization.id,
        org_slug=organization.slug,
        org_uuid=organization.org_uuid,
    )
