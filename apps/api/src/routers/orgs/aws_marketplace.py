"""Internal AWS Marketplace endpoints (SaaS only, cloud internal key).

The web app owns the public side: the fulfillment URL AWS posts buyers to, the
setup page and the EventBridge webhook. It calls these to do the AWS work and
keep the records, the same way Stripe billing calls ``update_org_plan``.
"""

from typing import Any, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.events.database import get_db_session
from src.routers.orgs.org_plan import verify_cloud_internal_key
from src.services.aws_marketplace import service

router = APIRouter(dependencies=[Depends(verify_cloud_internal_key)])


class ResolveRequest(BaseModel):
    registration_token: str = Field(min_length=1, max_length=4096)


class LinkRequest(BaseModel):
    registration_id: str = Field(min_length=1, max_length=64)
    org_id: int
    user_id: Optional[int] = None


class EventRequest(BaseModel):
    detail_type: Optional[str] = Field(default=None, alias="detail-type")
    detail: Any = None

    model_config = {"populate_by_name": True}


@router.post("/resolve", summary="Resolve a buyer's AWS Marketplace registration token")
async def api_resolve(body: ResolveRequest, db_session: AsyncSession = Depends(get_db_session)) -> dict:
    row = await service.resolve_registration(db_session, body.registration_token)
    return {"registration_id": row.registration_id, **service.registration_view(row)}


@router.get("/registrations/{registration_id}", summary="A pending or linked AWS Marketplace registration")
async def api_registration(registration_id: str, db_session: AsyncSession = Depends(get_db_session)) -> dict:
    row = await service.get_registration(db_session, registration_id)
    return service.registration_view(row)


@router.post("/link", summary="Attach an AWS Marketplace subscription to an organization")
async def api_link(
    request: Request, body: LinkRequest, db_session: AsyncSession = Depends(get_db_session)
) -> dict:
    row = await service.link_registration(
        request, db_session, body.registration_id, body.org_id, body.user_id
    )
    return service.registration_view(row)


@router.post("/events", summary="Apply an AWS Marketplace EventBridge event")
async def api_event(
    request: Request, body: EventRequest, db_session: AsyncSession = Depends(get_db_session)
) -> dict:
    return await service.handle_event(request, db_session, body.detail)


@router.post("/refresh", summary="Re-check every attached AWS Marketplace subscription")
async def api_refresh(request: Request, db_session: AsyncSession = Depends(get_db_session)) -> dict:
    return await service.refresh_due(request, db_session)


@router.get("/orgs/{org_id}", summary="Whether AWS Marketplace pays for an organization")
async def api_org(org_id: int, db_session: AsyncSession = Depends(get_db_session)) -> dict:
    return await service.org_billing(db_session, org_id)
