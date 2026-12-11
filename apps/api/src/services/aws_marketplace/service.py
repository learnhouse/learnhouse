"""AWS Marketplace SaaS fulfillment (SaaS deployment only).

Flow:

1. A buyer subscribes on AWS Marketplace. AWS POSTs them to our fulfillment
   URL with a registration token; the web app hands that token to
   :func:`resolve_registration`, which calls ``ResolveCustomer`` and records
   the buyer's AWS account and license. The browser only ever gets our own
   random ``registration_id``.
2. The buyer signs in and picks an organization. :func:`link_registration`
   reads the license's entitlement with ``GetEntitlements``, maps its
   dimension to a plan and writes that plan to the organization.
3. AWS sends agreement and license events through EventBridge; the web app
   forwards them to :func:`handle_event`, which re-reads the entitlement and
   moves the plan (or ends it). :func:`refresh_due` is the scheduled backstop.

Entitlements are always re-read from AWS. Event payloads only say which
license to look at, so a forged event can at worst trigger a refresh.

Credentials: ``AWS_MARKETPLACE_ACCESS_KEY_ID`` / ``AWS_MARKETPLACE_SECRET_ACCESS_KEY``
for an IAM user of the seller account allowed only
``aws-marketplace:ResolveCustomer`` and ``aws-marketplace:GetEntitlements``.
Dedicated names keep them apart from the storage credentials. Without them
boto3's default chain is used. ``AWS_MARKETPLACE_PRODUCT_CODE`` is the listing's
product code.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional

from fastapi import HTTPException, Request, status
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.aws_marketplace import AwsMarketplaceStatus, AwsMarketplaceSubscription

logger = logging.getLogger(__name__)

REGION = "us-east-1"  # The Marketplace APIs only exist in us-east-1.
REGISTRATION_TTL = timedelta(hours=24)

# Listing dimension (its API identifier on AWS) -> LearnHouse plan.
DIMENSION_PLANS: dict[str, str] = {
    "standard": "standard",
    "pro": "pro",
    "business": "business",
    "enterprise": "enterprise",
}
_PLAN_RANK = {"standard": 1, "pro": 2, "business": 3, "enterprise": 4}

_LICENSE_ARN = re.compile(r"^arn:aws:license-manager:[^\s]*:license[:/][\w-]+$")
_ACCOUNT_ID = re.compile(r"^\d{12}$")


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def configured_product_code() -> str:
    return os.getenv("AWS_MARKETPLACE_PRODUCT_CODE", "").strip()


def _client(service: str):
    import boto3

    kwargs: dict[str, Any] = {"region_name": REGION}
    key_id = os.getenv("AWS_MARKETPLACE_ACCESS_KEY_ID", "").strip()
    secret = os.getenv("AWS_MARKETPLACE_SECRET_ACCESS_KEY", "").strip()
    if key_id and secret:
        kwargs["aws_access_key_id"] = key_id
        kwargs["aws_secret_access_key"] = secret
    return boto3.client(service, **kwargs)


def _error_code(err: Exception) -> str:
    response = getattr(err, "response", None) or {}
    return str((response.get("Error") or {}).get("Code") or "")


# ---------------------------------------------------------------------------
# AWS calls (blocking boto3, run in a thread)
# ---------------------------------------------------------------------------


def _resolve_customer_sync(token: str) -> dict:
    return _client("meteringmarketplace").resolve_customer(RegistrationToken=token)


def _get_entitlements_sync(product_code: str, account_id: str) -> list[dict]:
    client = _client("marketplace-entitlement")
    entitlements: list[dict] = []
    token: Optional[str] = None
    for _ in range(20):  # safety cap; a buyer has a handful at most
        kwargs: dict[str, Any] = {
            "ProductCode": product_code,
            "Filter": {"CUSTOMER_AWS_ACCOUNT_ID": [account_id]},
        }
        if token:
            kwargs["NextToken"] = token
        page = client.get_entitlements(**kwargs)
        entitlements.extend(page.get("Entitlements") or [])
        token = page.get("NextToken")
        if not token:
            break
    return entitlements


def _entitled(ent: dict, now: datetime) -> bool:
    expires = _utc(ent.get("ExpirationDate"))
    if expires is not None and expires <= now:
        return False
    value = ent.get("Value") or {}
    if "IntegerValue" in value:
        return int(value["IntegerValue"] or 0) > 0
    if "BooleanValue" in value:
        return bool(value["BooleanValue"])
    # A contract entitlement with no value still means "has the dimension".
    return True


def best_entitlement(
    entitlements: Iterable[dict], license_arn: Optional[str], now: Optional[datetime] = None
) -> Optional[dict]:
    """The live entitlement granting the highest plan, for this license."""
    now = now or _now()
    best: Optional[dict] = None
    for ent in entitlements:
        if license_arn and ent.get("LicenseArn") and ent["LicenseArn"] != license_arn:
            continue
        plan = DIMENSION_PLANS.get(str(ent.get("Dimension") or "").lower())
        if not plan or not _entitled(ent, now):
            continue
        if best is None or _PLAN_RANK[plan] > _PLAN_RANK[DIMENSION_PLANS[best["Dimension"].lower()]]:
            best = ent
    return best


async def _fetch_entitlement(row: AwsMarketplaceSubscription) -> Optional[dict]:
    try:
        entitlements = await asyncio.to_thread(
            _get_entitlements_sync, row.product_code, row.customer_aws_account_id
        )
    except Exception as err:
        logger.error("[aws_marketplace] GetEntitlements failed (%s)", _error_code(err) or err)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not reach AWS Marketplace. Try again in a minute.",
        )
    return best_entitlement(entitlements, row.license_arn)


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


async def _by_registration(db: AsyncSession, registration_id: str) -> Optional[AwsMarketplaceSubscription]:
    return (
        await db.execute(
            select(AwsMarketplaceSubscription).where(
                AwsMarketplaceSubscription.registration_id == registration_id
            )
        )
    ).scalars().first()


async def _active_for_org(db: AsyncSession, org_id: int) -> Optional[AwsMarketplaceSubscription]:
    return (
        await db.execute(
            select(AwsMarketplaceSubscription).where(
                AwsMarketplaceSubscription.org_id == org_id,
                AwsMarketplaceSubscription.status == AwsMarketplaceStatus.ACTIVE,
            )
        )
    ).scalars().first()


async def aws_managed_plan(db: AsyncSession, org_id: int) -> Optional[str]:
    """The plan AWS Marketplace pays for on this org, or None when AWS does
    not bill it. Stripe billing leaves such an org alone."""
    row = await _active_for_org(db, org_id)
    return (row.plan or None) if row else None


def registration_view(row: AwsMarketplaceSubscription) -> dict:
    """What the setup page may show. No AWS identifiers beyond the last four
    digits of the buyer's account."""
    return {
        "status": row.status,
        "org_id": row.org_id,
        "plan": row.plan,
        "dimension": row.dimension,
        "expires_at": _utc(row.expires_at).isoformat() if row.expires_at else None,
        "account_hint": row.customer_aws_account_id[-4:],
    }


# ---------------------------------------------------------------------------
# Landing: resolve the AWS token
# ---------------------------------------------------------------------------


async def resolve_registration(db: AsyncSession, token: str) -> AwsMarketplaceSubscription:
    token = (token or "").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing registration token")

    try:
        resolved = await asyncio.to_thread(_resolve_customer_sync, token)
    except Exception as err:
        code = _error_code(err)
        if code in ("InvalidTokenException", "ExpiredTokenException"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This AWS Marketplace link is no longer valid. Open LearnHouse again from your AWS subscription.",
            )
        logger.error("[aws_marketplace] ResolveCustomer failed (%s)", code or err)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not reach AWS Marketplace. Try again in a minute.",
        )

    product_code = str(resolved.get("ProductCode") or "")
    expected = configured_product_code()
    if not product_code or (expected and product_code != expected):
        logger.error("[aws_marketplace] token for unexpected product %r", product_code)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown AWS Marketplace product")

    account_id = str(resolved.get("CustomerAWSAccountId") or "")
    if not _ACCOUNT_ID.match(account_id):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AWS Marketplace returned no account")
    license_arn = resolved.get("LicenseArn") or None

    query = select(AwsMarketplaceSubscription).where(
        AwsMarketplaceSubscription.product_code == product_code,
        AwsMarketplaceSubscription.customer_aws_account_id == account_id,
    )
    if license_arn:
        query = select(AwsMarketplaceSubscription).where(
            AwsMarketplaceSubscription.license_arn == license_arn
        )
    else:
        query = query.where(AwsMarketplaceSubscription.license_arn.is_(None))  # type: ignore[union-attr]
    row = (await db.execute(query)).scalars().first()

    now = _now()
    if row is None:
        row = AwsMarketplaceSubscription(
            registration_id=secrets.token_urlsafe(32),
            registration_expires_at=now + REGISTRATION_TTL,
            product_code=product_code,
            customer_aws_account_id=account_id,
            license_arn=license_arn,
            customer_identifier=resolved.get("CustomerIdentifier") or None,
            status=AwsMarketplaceStatus.PENDING,
            created_at=now,
            updated_at=now,
        )
    else:
        # A fresh handle on every landing: an old one may have leaked.
        row.registration_id = secrets.token_urlsafe(32)
        row.registration_expires_at = now + REGISTRATION_TTL
        row.updated_at = now
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def get_registration(db: AsyncSession, registration_id: str) -> AwsMarketplaceSubscription:
    row = await _by_registration(db, registration_id)
    if row is None or _utc(row.registration_expires_at) <= _now():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This AWS Marketplace link expired. Open LearnHouse again from your AWS subscription.",
        )
    return row


# ---------------------------------------------------------------------------
# Setup: attach the subscription to an organization
# ---------------------------------------------------------------------------


async def link_registration(
    request: Request,
    db: AsyncSession,
    registration_id: str,
    org_id: int,
    user_id: Optional[int],
) -> AwsMarketplaceSubscription:
    from src.services.plans.apply import apply_org_plan

    row = await get_registration(db, registration_id)
    if row.org_id and row.org_id != org_id and row.status == AwsMarketplaceStatus.ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This AWS subscription already pays for another organization.",
        )
    other = await _active_for_org(db, org_id)
    if other is not None and other.id != row.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This organization is already paid for by another AWS subscription.",
        )

    ent = await _fetch_entitlement(row)
    if ent is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="AWS has not confirmed this subscription yet. Try again in a minute.",
        )
    plan = DIMENSION_PLANS[str(ent["Dimension"]).lower()]

    # Claim the license for this org before touching its plan. The update only
    # matches while nobody else holds it, and the unique index allows one
    # active license per org, so of two links racing, exactly one wins.
    previous = {
        "org_id": row.org_id,
        "status": row.status,
        "linked_by_user_id": row.linked_by_user_id,
        "dimension": row.dimension,
        "plan": row.plan,
        "expires_at": row.expires_at,
        "updated_at": row.updated_at,
    }
    row_id = row.id
    await _claim(
        db,
        row_id,
        {
            "org_id": org_id,
            "status": AwsMarketplaceStatus.ACTIVE,
            "linked_by_user_id": user_id,
            "dimension": str(ent["Dimension"]),
            "plan": plan,
            "expires_at": _utc(ent.get("ExpirationDate")),
            "updated_at": _now(),
        },
        org_id,
    )

    try:
        # Raises for a missing or demo organization.
        await apply_org_plan(request, db, org_id, plan)
    except Exception:
        await db.rollback()
        await db.execute(
            update(AwsMarketplaceSubscription)
            .where(AwsMarketplaceSubscription.id == row_id)
            .values(**previous)
            .execution_options(synchronize_session=False)
        )
        await db.commit()
        raise

    row = (
        await db.execute(select(AwsMarketplaceSubscription).where(AwsMarketplaceSubscription.id == row_id))
    ).scalars().one()
    await db.refresh(row)
    logger.info("[aws_marketplace] org %s linked on plan %s", org_id, plan)
    return row


async def _claim(db: AsyncSession, row_id: int, values: dict, org_id: int) -> None:
    table = AwsMarketplaceSubscription
    stmt = (
        update(table)
        .where(
            table.id == row_id,
            or_(
                table.org_id.is_(None),  # type: ignore[union-attr]
                table.org_id == org_id,
                table.status != AwsMarketplaceStatus.ACTIVE,
            ),
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    try:
        result = await db.execute(stmt)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This organization is already paid for by another AWS subscription.",
        )
    if result.rowcount != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This AWS subscription already pays for another organization.",
        )


# ---------------------------------------------------------------------------
# Changes: events and the scheduled backstop
# ---------------------------------------------------------------------------


async def refresh_subscription(
    request: Request, db: AsyncSession, row: AwsMarketplaceSubscription
) -> str:
    """Re-read one license's entitlement and bring the row (and its org's
    plan) in line. Returns what happened."""
    from src.services.plans.apply import apply_org_plan

    ent = await _fetch_entitlement(row)
    now = _now()
    row_id, org_id, was = row.id, row.org_id, row.status

    if ent is not None and org_id and was == AwsMarketplaceStatus.ENDED:
        current = await _active_for_org(db, org_id)
        if current is not None and current.id != row_id:
            # The org moved to another license meanwhile; that one decides.
            return "superseded"

    if ent is not None:
        plan = DIMENSION_PLANS[str(ent["Dimension"]).lower()]
        if org_id and was != AwsMarketplaceStatus.PENDING:
            await apply_org_plan(request, db, org_id, plan)
        row = (await db.execute(select(AwsMarketplaceSubscription).where(AwsMarketplaceSubscription.id == row_id))).scalars().one()
        row.dimension = str(ent["Dimension"])
        row.plan = plan
        row.expires_at = _utc(ent.get("ExpirationDate"))
        if org_id and was == AwsMarketplaceStatus.ENDED:
            row.status = AwsMarketplaceStatus.ACTIVE
        row.updated_at = now
        db.add(row)
        await db.commit()
        return "renewed" if was == AwsMarketplaceStatus.ENDED and org_id else "updated"

    if was == AwsMarketplaceStatus.ENDED:
        return "unchanged"
    # Mark it ended first so the free-plan write below is not refused as
    # AWS-managed by anything that checks.
    row.status = AwsMarketplaceStatus.ENDED if org_id else row.status
    row.updated_at = now
    db.add(row)
    await db.commit()
    if org_id and was == AwsMarketplaceStatus.ACTIVE:
        await apply_org_plan(request, db, org_id, "free")
        logger.info("[aws_marketplace] org %s subscription ended, moved to free", org_id)
        return "ended"
    return "unchanged"


def _walk(value: Any) -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key), item
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def event_targets(detail: Any) -> tuple[set[str], set[str]]:
    """License ARNs and buyer account ids named anywhere in an event's detail.

    The two AWS detail types (Purchase Agreement Created / License Updated -
    Manufacturer) nest these differently; collecting them by shape keeps this
    working if AWS adds fields."""
    arns: set[str] = set()
    accounts: set[str] = set()
    for key, item in _walk(detail):
        if isinstance(item, str) and _LICENSE_ARN.match(item):
            arns.add(item)
        elif key == "acceptor" and isinstance(item, dict):
            account = str(item.get("accountId") or "")
            if _ACCOUNT_ID.match(account):
                accounts.add(account)
    return arns, accounts


async def handle_event(request: Request, db: AsyncSession, detail: Any) -> dict:
    arns, accounts = event_targets(detail)
    rows: dict[int, AwsMarketplaceSubscription] = {}
    if arns:
        for row in (
            await db.execute(
                select(AwsMarketplaceSubscription).where(
                    AwsMarketplaceSubscription.license_arn.in_(sorted(arns))  # type: ignore[union-attr]
                )
            )
        ).scalars().all():
            rows[row.id] = row
    if not rows and accounts:
        for row in (
            await db.execute(
                select(AwsMarketplaceSubscription).where(
                    AwsMarketplaceSubscription.customer_aws_account_id.in_(sorted(accounts))  # type: ignore[attr-defined]
                )
            )
        ).scalars().all():
            rows[row.id] = row

    results: dict[str, int] = {}
    for row in list(rows.values()):
        outcome = await refresh_subscription(request, db, row)
        results[outcome] = results.get(outcome, 0) + 1
    return {"matched": len(rows), "results": results}


async def refresh_due(request: Request, db: AsyncSession) -> dict:
    """Re-check every attached subscription. Catches a missed event: an
    agreement that ran out or was renewed without our hearing about it."""
    rows = (
        await db.execute(
            select(AwsMarketplaceSubscription).where(
                AwsMarketplaceSubscription.org_id.is_not(None),  # type: ignore[union-attr]
                AwsMarketplaceSubscription.status.in_(  # type: ignore[attr-defined]
                    [AwsMarketplaceStatus.ACTIVE, AwsMarketplaceStatus.ENDED]
                ),
            )
        )
    ).scalars().all()
    results: dict[str, int] = {}
    errors = 0
    for row in rows:
        try:
            outcome = await refresh_subscription(request, db, row)
        except HTTPException as err:
            errors += 1
            logger.error("[aws_marketplace] refresh of subscription %s failed: %s", row.id, err.detail)
            continue
        results[outcome] = results.get(outcome, 0) + 1
    return {"checked": len(rows), "results": results, "errors": errors}


async def org_billing(db: AsyncSession, org_id: int) -> dict:
    """For the billing page: whether AWS Marketplace pays for this org."""
    row = await _active_for_org(db, org_id)
    if row is None:
        return {"managed": False}
    return {
        "managed": True,
        "plan": row.plan,
        "expires_at": _utc(row.expires_at).isoformat() if row.expires_at else None,
    }
