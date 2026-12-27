"""
Zapier integration router.

These endpoints are called by the Zapier Platform (not the LearnHouse dashboard)
and MUST be authenticated via an API token (``Authorization: Bearer lh_...``).
The token carries the organization scope; no ``org_id`` appears in the URL.

Pattern: REST Hooks. When a Zap is enabled, Zapier calls ``POST /subscriptions``
with a target URL; we create a ``WebhookEndpoint`` tagged ``source="zapier"``.
The existing dispatcher delivers events to it just like any other webhook.
When the Zap is disabled, Zapier calls ``DELETE /subscriptions/{id}``.
"""

import asyncio
import secrets
from datetime import datetime
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlmodel import select, col
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.events.database import get_db_session
from src.db.courses.courses import Course
from src.db.organizations import Organization
from src.db.usergroups import UserGroup
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, User
from src.db.webhooks import WebhookEndpoint
from src.security.auth import get_current_user
from src.security.org_auth import require_org_admin
from src.security.features_utils.plan_check import get_org_plan
from src.security.features_utils.plans import plan_meets_requirement
from src.services.webhooks.crypto import encrypt_secret
from src.services.webhooks.dispatch import invalidate_active_endpoint_cache
from src.services.webhooks.events import WEBHOOK_EVENTS
# Reuse the same SSRF guard as the manual webhook create path so both code
# paths enforce identical validation. The leading underscore is conventional,
# not enforced; importing it here is deliberate to avoid duplicating the
# logic across files.
from src.services.webhooks.webhooks import (
    _validate_webhook_url,
    enforce_webhook_endpoint_cap,
)
# Same per-org creation throttle as the dashboard create route.
from src.routers.webhooks import _enforce_webhook_rate_limit


router = APIRouter()


# ---------------------------------------------------------------------------
# Shared plumbing
# ---------------------------------------------------------------------------


def _require_api_token(current_user) -> APITokenUser:
    if not isinstance(current_user, APITokenUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Zapier endpoints require an API token (Authorization: Bearer lh_...)",
        )
    return current_user


async def _require_pro_plan(org_id: int, db_session: AsyncSession) -> None:
    from src.security.features_utils.plan_check import org_grant

    current_plan = await get_org_plan(org_id, db_session)
    if not plan_meets_requirement(current_plan, "pro") and not await org_grant(org_id, "api_tokens", db_session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Zapier integration requires a Pro plan or higher. "
                f"Your organization is currently on the {current_plan.capitalize()} plan."
            ),
        )


def _require_token_right(api_user: APITokenUser, resource: str) -> None:
    """Listing endpoints return org data (member emails, cohorts): the token
    needs the matching read right, like every other API-token route."""
    rights = api_user.rights or {}
    if isinstance(rights, dict):
        allowed = bool((rights.get(resource) or {}).get("action_read", False))
    else:
        allowed = bool(getattr(getattr(rights, resource, None), "action_read", False))
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"API token does not have 'read' permission for {resource}",
        )


# Token rights bucket that also covers an event's resource, by event-name
# prefix. Events of other kinds need only the users right below.
_EVENT_BUCKETS = {
    "course": "courses",
    "activity": "courses",
    "assignment": "assignments",
    "certificate": "certifications",
    "folder": "folders",
    "usergroup": "usergroups",
}


def _require_subscription_rights(api_user: APITokenUser, event: Optional[str] = None) -> None:
    """A subscription is a standing feed of org events, most of which name the
    member they concern, so managing one takes the token's own ``users`` read
    right (not just its creator's admin role), plus the read right on the
    event's resource when it has one."""
    _require_token_right(api_user, "users")
    if event:
        bucket = _EVENT_BUCKETS.get(event.split("_", 1)[0])
        if bucket:
            _require_token_right(api_user, bucket)


async def _zapier_context(
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    api_user = _require_api_token(current_user)
    await _require_pro_plan(api_user.org_id, db_session)
    return api_user, db_session


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class ZapierMeResponse(BaseModel):
    org_id: int
    org_name: str
    org_slug: str
    token_id: int
    token_name: str


class ZapierCourseItem(BaseModel):
    id: int
    course_uuid: str
    name: str


class ZapierUserItem(BaseModel):
    id: int
    user_uuid: str
    email: str
    username: str
    first_name: str
    last_name: str


class ZapierUserGroupItem(BaseModel):
    id: int
    usergroup_uuid: str
    name: str
    description: str


class ZapierSubscriptionCreate(BaseModel):
    target_url: str = Field(..., description="Zapier's REST Hook callback URL")
    event: str = Field(..., description="A single event name from /events")
    zap_id: Optional[str] = Field(None, description="Zapier's internal Zap identifier")
    zap_name: Optional[str] = Field(None, description="Human-readable Zap name")


class ZapierSubscriptionResponse(BaseModel):
    id: int
    webhook_uuid: str
    target_url: str
    event: str
    zap_id: Optional[str] = None
    zap_name: Optional[str] = None
    is_active: bool


def _validate_event(event: str) -> None:
    if event not in WEBHOOK_EVENTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown event: {event}",
        )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/me",
    response_model=ZapierMeResponse,
    summary="Identify Zapier caller",
    description=(
        "Return the organization and token identity for the current Zapier API token. "
        "Used by Zapier as the auth test endpoint."
    ),
    responses={
        200: {"description": "Organization and token identity for the current Zapier caller.", "model": ZapierMeResponse},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
        404: {"description": "Organization not found for this token"},
    },
)
async def zapier_me(ctx=Depends(_zapier_context)) -> ZapierMeResponse:
    api_user, db_session = ctx
    org_query = select(Organization).where(Organization.id == api_user.org_id)
    org = (await db_session.execute(org_query)).scalars().first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found for this token",
        )
    return ZapierMeResponse(
        org_id=api_user.org_id,
        org_name=org.name,
        org_slug=org.slug,
        token_id=api_user.id,
        token_name=api_user.token_name,
    )


@router.get(
    "/events",
    summary="List webhook events",
    description="List every webhook event name a Zap can subscribe to.",
    responses={
        200: {"description": "Dictionary with `events`: the full list of supported event names."},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
    },
)
async def zapier_list_events(ctx=Depends(_zapier_context)) -> dict:
    return {"events": WEBHOOK_EVENTS}


@router.get(
    "/courses",
    response_model=List[ZapierCourseItem],
    summary="List courses for Zapier",
    description="List courses in the caller's organization for use as Zapier trigger samples. Maximum 500 rows.",
    responses={
        200: {"description": "List of courses in the caller's organization."},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
    },
)
async def zapier_list_courses(
    limit: int = 100,
    ctx=Depends(_zapier_context),
) -> List[ZapierCourseItem]:
    api_user, db_session = ctx
    _require_token_right(api_user, "courses")
    query = (
        select(Course)
        .where(Course.org_id == api_user.org_id)
        .order_by(col(Course.creation_date).desc())
        .limit(max(1, min(limit, 500)))
    )
    courses = (await db_session.execute(query)).scalars().all()
    return [
        ZapierCourseItem(id=c.id or 0, course_uuid=c.course_uuid, name=c.name)
        for c in courses
    ]


@router.get(
    "/users",
    response_model=List[ZapierUserItem],
    summary="List users for Zapier",
    description="List users that belong to the caller's organization for use as Zapier trigger samples. Maximum 500 rows.",
    responses={
        200: {"description": "List of users in the caller's organization."},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
    },
)
async def zapier_list_users(
    limit: int = 100,
    ctx=Depends(_zapier_context),
) -> List[ZapierUserItem]:
    api_user, db_session = ctx
    _require_token_right(api_user, "users")
    query = (
        select(User)
        .join(UserOrganization, UserOrganization.user_id == User.id)  # type: ignore
        .where(UserOrganization.org_id == api_user.org_id)
        .limit(max(1, min(limit, 500)))
    )
    users = (await db_session.execute(query)).scalars().all()
    return [
        ZapierUserItem(
            id=u.id or 0,
            user_uuid=u.user_uuid,
            email=u.email or "",
            username=u.username or "",
            first_name=u.first_name or "",
            last_name=u.last_name or "",
        )
        for u in users
    ]


@router.get(
    "/usergroups",
    response_model=List[ZapierUserGroupItem],
    summary="List user groups for Zapier",
    description="List cohorts / user groups in the caller's organization. Maximum 500 rows.",
    responses={
        200: {"description": "List of user groups in the caller's organization."},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
    },
)
async def zapier_list_usergroups(
    limit: int = 100,
    ctx=Depends(_zapier_context),
) -> List[ZapierUserGroupItem]:
    api_user, db_session = ctx
    _require_token_right(api_user, "usergroups")
    query = (
        select(UserGroup)
        .where(UserGroup.org_id == api_user.org_id)
        .limit(max(1, min(limit, 500)))
    )
    groups = (await db_session.execute(query)).scalars().all()
    return [
        ZapierUserGroupItem(
            id=g.id or 0,
            usergroup_uuid=g.usergroup_uuid,
            name=g.name,
            description=g.description or "",
        )
        for g in groups
    ]


@router.post(
    "/subscriptions",
    response_model=ZapierSubscriptionResponse,
    status_code=201,
    summary="Create Zap subscription",
    description=(
        "Register a Zapier REST Hook subscription. Called by Zapier when a Zap is enabled. "
        "Creates a webhook endpoint tagged `source=\"zapier\"` that the dispatcher will deliver events to."
    ),
    responses={
        201: {"description": "Subscription created: webhook endpoint registered for the given event.", "model": ZapierSubscriptionResponse},
        400: {"description": "Unknown event name or invalid target URL (SSRF guard)"},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
    },
)
async def zapier_create_subscription(
    request: Request,
    payload: ZapierSubscriptionCreate,
    ctx=Depends(_zapier_context),
) -> ZapierSubscriptionResponse:
    api_user, db_session = ctx
    # A subscription is an outbound event feed carrying member data: the
    # same admin gate manual webhook endpoints have.
    await require_org_admin(api_user.created_by_user_id, api_user.org_id, db_session)
    _validate_event(payload.event)
    _require_subscription_rights(api_user, payload.event)
    await asyncio.to_thread(_validate_webhook_url, payload.target_url)
    # Subscriptions are webhook endpoints: same creation rate limit and
    # per-org cap as the dashboard path, so a token cannot add them unbounded.
    _enforce_webhook_rate_limit(api_user.org_id, "create")
    await enforce_webhook_endpoint_cap(db_session, api_user.org_id)

    now = str(datetime.now())
    description = f"Zapier: {payload.zap_name}" if payload.zap_name else "Zapier integration"

    # The signing secret is never returned to Zapier; Zapier's Catch Hook
    # authenticates its own inbound URL, so signatures are unused here. We
    # still persist one so the dispatcher can sign the payload exactly like
    # any other webhook (defence in depth).
    plaintext_secret = f"whsec_{secrets.token_urlsafe(32)}"

    endpoint = WebhookEndpoint(
        webhook_uuid=f"webhook_{uuid4()}",
        org_id=api_user.org_id,
        url=payload.target_url,
        secret_encrypted=encrypt_secret(plaintext_secret),
        description=description,
        events=[payload.event],
        is_active=True,
        source="zapier",
        zap_name=payload.zap_name,
        zap_id=payload.zap_id,
        # Attribute the row to whoever originally created the API token that
        # Zapier is using. webhook_endpoint.created_by_user_id has a NOT NULL
        # FK to user.id, so we cannot leave this as 0 or None.
        created_by_user_id=api_user.created_by_user_id,
        creation_date=now,
        update_date=now,
    )

    db_session.add(endpoint)
    await db_session.commit()
    await db_session.refresh(endpoint)
    # The dispatcher caches "org has no active endpoint"; drop it so the new
    # subscription starts receiving events immediately.
    invalidate_active_endpoint_cache(api_user.org_id)

    return ZapierSubscriptionResponse(
        id=endpoint.id or 0,
        webhook_uuid=endpoint.webhook_uuid,
        target_url=endpoint.url,
        event=payload.event,
        zap_id=endpoint.zap_id,
        zap_name=endpoint.zap_name,
        is_active=endpoint.is_active,
    )


@router.get(
    "/subscriptions",
    response_model=List[ZapierSubscriptionResponse],
    summary="List Zap subscriptions",
    description="List every active Zapier REST Hook subscription for the caller's organization.",
    responses={
        200: {"description": "List of Zapier subscriptions for the caller's organization."},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
    },
)
async def zapier_list_subscriptions(
    ctx=Depends(_zapier_context),
) -> List[ZapierSubscriptionResponse]:
    api_user, db_session = ctx
    # Subscriptions expose webhook target URLs: same admin gate as subscribe.
    await require_org_admin(api_user.created_by_user_id, api_user.org_id, db_session)
    _require_subscription_rights(api_user)
    query = select(WebhookEndpoint).where(
        WebhookEndpoint.org_id == api_user.org_id,
        WebhookEndpoint.source == "zapier",
    )
    endpoints = (await db_session.execute(query)).scalars().all()
    return [
        ZapierSubscriptionResponse(
            id=ep.id or 0,
            webhook_uuid=ep.webhook_uuid,
            target_url=ep.url,
            event=ep.events[0] if ep.events else "",
            zap_id=ep.zap_id,
            zap_name=ep.zap_name,
            is_active=ep.is_active,
        )
        for ep in endpoints
    ]


@router.delete(
    "/subscriptions/{subscription_id}",
    summary="Delete Zap subscription",
    description="Delete a Zapier REST Hook subscription. Called by Zapier when a Zap is disabled or deleted.",
    responses={
        200: {"description": "Subscription deleted."},
        401: {"description": "Missing or invalid API token"},
        403: {"description": "Organization plan does not include Zapier integration (Pro+ required)"},
        404: {"description": "Subscription not found"},
    },
)
async def zapier_delete_subscription(
    subscription_id: int,
    ctx=Depends(_zapier_context),
) -> dict:
    api_user, db_session = ctx
    # Removing an outbound event feed takes the same admin gate as adding one,
    # but not the token-rights check: a token minted before that check existed
    # must still be able to switch off the feeds it created.
    await require_org_admin(api_user.created_by_user_id, api_user.org_id, db_session)
    query = select(WebhookEndpoint).where(
        WebhookEndpoint.id == subscription_id,
        WebhookEndpoint.org_id == api_user.org_id,
        WebhookEndpoint.source == "zapier",
    )
    endpoint = (await db_session.execute(query)).scalars().first()
    if not endpoint:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subscription not found",
        )

    await db_session.delete(endpoint)
    await db_session.commit()
    invalidate_active_endpoint_cache(api_user.org_id)
    return {"detail": "Subscription deleted"}
