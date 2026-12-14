"""Reports and blocks (``/api/v1/moderation``).

Members report discussions, replies, messages and people; org admins review
the reports. Anyone signed in can block someone. Personal actions only, so
API tokens are refused.
"""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.events.database import get_db_session
from src.db.users import PublicUser
from src.security.api_token_utils import get_authenticated_non_api_token_user
from src.services.moderation import reports as reports_service
from src.services.moderation import user_blocks as blocks_service

router = APIRouter()

CurrentUser = Depends(get_authenticated_non_api_token_user)


# ============================================================================
# Response shapes
# ============================================================================


class ModerationUser(BaseModel):
    user_uuid: str
    username: str
    first_name: str
    last_name: str
    avatar_image: str = ""


class ReportCreated(BaseModel):
    report_uuid: str
    status: Literal["open", "resolved", "dismissed"]
    creation_date: str


class ReportContext(BaseModel):
    community_uuid: Optional[str] = None
    discussion_uuid: Optional[str] = None


class ReportItem(BaseModel):
    report_uuid: str
    status: Literal["open", "resolved", "dismissed"]
    reason: str
    details: Optional[str] = None
    target_type: Literal["discussion", "comment", "message", "user"]
    target_uuid: str
    content_snapshot: Optional[str] = None
    creation_date: str
    resolved_at: Optional[str] = None
    resolution_note: Optional[str] = None
    reporter: Optional[ModerationUser] = None
    target_user: Optional[ModerationUser] = None
    report_count: int
    context: ReportContext


class ReportList(BaseModel):
    items: list[ReportItem]
    total: int


class UserBlockRead(BaseModel):
    user_uuid: str
    creation_date: str


class UserBlockItem(BaseModel):
    user: ModerationUser
    creation_date: str


class UserBlockList(BaseModel):
    items: list[UserBlockItem]


# ============================================================================
# Reports
# ============================================================================


@router.post(
    "/reports",
    response_model=ReportCreated,
    status_code=201,
    summary="Report content or a person",
    description=(
        "Report a discussion, a reply, a message or a member of the organization to its admins. "
        "Reporting the same thing again while your first report is still open returns that report (200)."
    ),
    responses={
        200: {"description": "You already have an open report on this; it is returned.", "model": ReportCreated},
        201: {"description": "Report filed.", "model": ReportCreated},
        400: {"description": "You can't report yourself or your own content"},
        401: {"description": "Authentication required"},
        404: {"description": "Content or person not found (or not visible to you)"},
        429: {"description": "Too many reports"},
    },
)
async def api_create_report(
    request: Request,
    body: reports_service.ReportCreate,
    response: Response,
    current_user: PublicUser = CurrentUser,
    db_session: AsyncSession = Depends(get_db_session),
):
    report, created = await reports_service.create_report(request, body, current_user, db_session)
    if not created:
        response.status_code = 200
    return report


@router.get(
    "/reports",
    response_model=ReportList,
    summary="List reports",
    description="Reports filed in an organization, newest first. Organization admins only.",
    responses={
        200: {"description": "A page of reports and the total.", "model": ReportList},
        401: {"description": "Authentication required"},
        403: {"description": "Not an admin of this organization"},
    },
)
async def api_list_reports(
    org_id: int,
    status: reports_service.StatusFilter = "open",
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: PublicUser = CurrentUser,
    db_session: AsyncSession = Depends(get_db_session),
):
    return await reports_service.list_reports(org_id, status, page, limit, current_user, db_session)


@router.put(
    "/reports/{report_uuid}",
    response_model=ReportItem,
    summary="Resolve or dismiss a report",
    description=(
        "Close a report as resolved or dismissed, optionally removing the reported content. "
        "Every other open report on the same content is closed the same way. Organization admins only."
    ),
    responses={
        200: {"description": "The updated report.", "model": ReportItem},
        401: {"description": "Authentication required"},
        403: {"description": "Not an admin of this organization"},
        404: {"description": "Report not found"},
    },
)
async def api_update_report(
    request: Request,
    report_uuid: str,
    body: reports_service.ReportUpdate,
    current_user: PublicUser = CurrentUser,
    db_session: AsyncSession = Depends(get_db_session),
):
    return await reports_service.update_report(request, report_uuid, body, current_user, db_session)


# ============================================================================
# Blocks
# ============================================================================


@router.post(
    "/blocks",
    response_model=UserBlockRead,
    status_code=201,
    summary="Block someone",
    description=(
        "Stop seeing someone's discussions, replies and group messages, and stop direct messages "
        "in both directions. Blocking someone already blocked returns the block (200)."
    ),
    responses={
        200: {"description": "Already blocked.", "model": UserBlockRead},
        201: {"description": "Blocked.", "model": UserBlockRead},
        400: {"description": "You can't block yourself"},
        401: {"description": "Authentication required"},
        404: {"description": "User not found"},
    },
)
async def api_block_user(
    body: blocks_service.UserBlockCreate,
    response: Response,
    current_user: PublicUser = CurrentUser,
    db_session: AsyncSession = Depends(get_db_session),
):
    block, created = await blocks_service.block_user(body, current_user, db_session)
    if not created:
        response.status_code = 200
    return block


@router.delete(
    "/blocks/{user_uuid}",
    status_code=204,
    summary="Unblock someone",
    description="Remove a block. Succeeds even when the person was not blocked.",
    responses={204: {"description": "Not blocked anymore."}, 401: {"description": "Authentication required"}},
)
async def api_unblock_user(
    user_uuid: str,
    current_user: PublicUser = CurrentUser,
    db_session: AsyncSession = Depends(get_db_session),
):
    await blocks_service.unblock_user(user_uuid, current_user, db_session)
    return Response(status_code=204)


@router.get(
    "/blocks",
    response_model=UserBlockList,
    summary="People I blocked",
    description="Everyone you blocked, most recent first.",
    responses={200: {"description": "Your blocks.", "model": UserBlockList}, 401: {"description": "Authentication required"}},
)
async def api_list_blocks(
    current_user: PublicUser = CurrentUser,
    db_session: AsyncSession = Depends(get_db_session),
):
    return await blocks_service.list_blocks(current_user, db_session)
