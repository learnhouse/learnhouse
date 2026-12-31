"""Reports: members flag a discussion, a reply, a message or a person, and
the org's admins review them.

A report stores a plain-text snapshot of what was reported and who wrote it,
so the review still works after the content is edited or deleted. For a
message the snapshot is the only part of the conversation admins ever see.

Who may report: a member of the org who can see the target (for a message, a
member of its conversation). Anything else reads as missing (404), so report
calls can't be used to probe for uuids. Who reviews: the org's admins and
maintainers, the same people who may pin, lock and delete discussions.
"""

from __future__ import annotations

from typing import Literal, Optional
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.ee_hooks import audit_event, require_ee_resource_paid_access
from src.db.communities.communities import Community
from src.db.communities.discussion_comments import DiscussionComment
from src.db.communities.discussions import Discussion
from src.core.ee_hooks import get_ee_module
from src.db.messaging import Conversation, ConversationMember, Message
from src.db.moderation import ContentReport
from src.db.user_organizations import UserOrganization
from src.db.users import User
from src.security.org_auth import enforce_org_mfa, is_org_member
from src.security.rbac import AccessAction, check_resource_access
from src.security.rbac.rbac import authorization_verify_org_admin_by_id
from src.services.moderation.user_blocks import now_iso, user_card

TargetType = Literal["discussion", "comment", "message", "user"]
Reason = Literal["spam", "harassment", "hate", "sexual", "violence", "self_harm", "other"]
StatusFilter = Literal["open", "resolved", "dismissed", "all"]

SNAPSHOT_MAX_CHARS = 2000
REPORTS_PER_HOUR = 20
REVIEW_PATH = "/dash/users/settings/reports"


class ReportCreate(BaseModel):
    org_id: int
    target_type: TargetType
    target_uuid: str = Field(min_length=1, max_length=100)
    reason: Reason
    details: Optional[str] = Field(default=None, max_length=1000)


class ReportUpdate(BaseModel):
    status: Literal["resolved", "dismissed"]
    note: Optional[str] = Field(default=None, max_length=1000)
    remove_content: bool = False


def _clip(text: Optional[str]) -> Optional[str]:
    text = (text or "").strip()
    if not text:
        return None
    return text if len(text) <= SNAPSHOT_MAX_CHARS else text[: SNAPSHOT_MAX_CHARS - 1].rstrip() + "…"


def _plain(content: Optional[str]) -> str:
    """Discussion and reply bodies may be tiptap JSON; keep only their text."""
    from src.services.communities.moderation import parse_content_for_moderation

    return parse_content_for_moderation(content or "")


def enforce_report_rate(user_id: int) -> None:
    from src.services.security.rate_limiting import check_rate_limit

    allowed, _count, retry_after = check_rate_limit(
        key=f"report_create:{user_id}", max_attempts=REPORTS_PER_HOUR, window_seconds=3600
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail={"code": "RATE_LIMITED", "message": "You're sending reports too fast.", "retry_after": retry_after},
            headers={"Retry-After": str(retry_after)},
        )


async def require_org_moderator(user_id: int, org_id: int, db: AsyncSession) -> None:
    if not await authorization_verify_org_admin_by_id(user_id, org_id, db):
        raise HTTPException(status_code=403, detail="Only organization admins can review reports")
    await enforce_org_mfa(user_id, org_id, db)


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------


_NOT_FOUND = HTTPException(status_code=404, detail="Content not found")


async def _community_uuid(community_id: int, db: AsyncSession) -> Optional[str]:
    return (await db.execute(
        select(Community.community_uuid).where(Community.id == community_id)
    )).scalars().first()


async def _readable_community(request: Request, community_id: int, user: User, db: AsyncSession) -> Optional[str]:
    """The community's uuid when the reporter may read it, else 404: content
    in a community they can't open can't be reported (or probed for)."""
    community_uuid = await _community_uuid(community_id, db)
    try:
        await check_resource_access(request, db, user, community_uuid, AccessAction.READ)
        await require_ee_resource_paid_access(request, db, user, community_uuid)
    except HTTPException:
        raise _NOT_FOUND from None
    return community_uuid


async def _resolve_target(
    request: Request, body: ReportCreate, user: User, db: AsyncSession
) -> tuple[Optional[int], Optional[str], Optional[dict]]:
    """(author id, text snapshot, context) of what is being reported, or 404
    when the reporter can't see it in this org."""
    if body.target_type == "discussion":
        discussion = (await db.execute(select(Discussion).where(
            Discussion.discussion_uuid == body.target_uuid, Discussion.org_id == body.org_id
        ))).scalars().first()
        if discussion is None:
            raise _NOT_FOUND
        snapshot = _clip(f"{discussion.title}\n\n{_plain(discussion.content)}")
        context = {
            "community_uuid": await _readable_community(request, discussion.community_id, user, db),
            "discussion_uuid": discussion.discussion_uuid,
        }
        return discussion.author_id, snapshot, context

    if body.target_type == "comment":
        row = (await db.execute(
            select(DiscussionComment, Discussion)
            .join(Discussion, Discussion.id == DiscussionComment.discussion_id)
            .where(DiscussionComment.comment_uuid == body.target_uuid, Discussion.org_id == body.org_id)
        )).first()
        if row is None:
            raise _NOT_FOUND
        comment, discussion = row
        context = {
            "community_uuid": await _readable_community(request, discussion.community_id, user, db),
            "discussion_uuid": discussion.discussion_uuid,
        }
        return comment.author_id, _clip(_plain(comment.content)), context

    if body.target_type == "message":
        msg = (await db.execute(select(Message).where(
            Message.message_uuid == body.target_uuid,
            Message.org_id == body.org_id,
            Message.deleted_at.is_(None),  # type: ignore[union-attr]
        ))).scalars().first()
        if msg is None:
            raise _NOT_FOUND
        member = (await db.execute(select(ConversationMember.id).where(
            ConversationMember.conversation_id == msg.conversation_id,
            ConversationMember.user_id == user.id,
        ))).first()
        if member is None:
            raise _NOT_FOUND
        # No conversation link: admins review the snapshot, not the thread.
        return msg.sender_user_id, _clip(msg.content), None

    target = (await db.execute(
        select(User)
        .join(UserOrganization, UserOrganization.user_id == User.id)
        .where(User.user_uuid == body.target_uuid, UserOrganization.org_id == body.org_id)
    )).scalars().first()
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    return target.id, None, None


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------


async def serialize_reports(reports: list[ContentReport], db: AsyncSession) -> list[dict]:
    if not reports:
        return []
    user_ids = {r.reporter_user_id for r in reports} | {r.target_user_id for r in reports if r.target_user_id}
    users = {u.id: u for u in (await db.execute(
        select(User).where(User.id.in_(user_ids))  # type: ignore[union-attr]
    )).scalars().all()}
    # Open reports per target, for every target on the page in one query.
    org_ids = {r.org_id for r in reports}
    target_uuids = {r.target_uuid for r in reports}
    counts = {
        (org_id, target_type, target_uuid): n
        for org_id, target_type, target_uuid, n in (await db.execute(
            select(ContentReport.org_id, ContentReport.target_type, ContentReport.target_uuid, func.count(ContentReport.id))
            .where(
                ContentReport.org_id.in_(org_ids),  # type: ignore[attr-defined]
                ContentReport.target_uuid.in_(target_uuids),  # type: ignore[attr-defined]
                ContentReport.status == "open",
            )
            .group_by(ContentReport.org_id, ContentReport.target_type, ContentReport.target_uuid)
        )).all()
    }
    out = []
    for r in reports:
        reporter = users.get(r.reporter_user_id)
        target_user = users.get(r.target_user_id) if r.target_user_id else None
        out.append({
            "report_uuid": r.report_uuid,
            "status": r.status,
            "reason": r.reason,
            "details": r.details,
            "target_type": r.target_type,
            "target_uuid": r.target_uuid,
            "content_snapshot": r.content_snapshot,
            "creation_date": r.creation_date,
            "resolved_at": r.resolved_at,
            "resolution_note": r.resolution_note,
            "reporter": user_card(reporter) if reporter else None,
            "target_user": user_card(target_user) if target_user else None,
            "report_count": counts.get((r.org_id, r.target_type, r.target_uuid), 0),
            "context": r.context or {},
        })
    return out


def created_view(report: ContentReport) -> dict:
    return {"report_uuid": report.report_uuid, "status": report.status, "creation_date": report.creation_date}


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


async def _notify_reviewers(report: ContentReport, reporter: User, db: AsyncSession) -> None:
    from src.services.notifications.emit import emit_admin

    name = f"{reporter.first_name or ''} {reporter.last_name or ''}".strip() or reporter.username
    await emit_admin(
        db,
        "content_reported",
        org_id=report.org_id,
        title="New report to review",
        body=f"{name} reported a {report.target_type.replace('_', ' ')} ({report.reason.replace('_', ' ')})",
        params={"actor": name, "reason": report.reason, "target_type": report.target_type},
        data={"report_uuid": report.report_uuid, "target_type": report.target_type},
        path=REVIEW_PATH,
        actor_id=reporter.id,
        group_key=f"content_reported:{report.org_id}",
        # The person reported never hears about it from here.
        exclude=[report.target_user_id],
    )


async def create_report(request: Request, body: ReportCreate, user: User, db: AsyncSession) -> tuple[dict, bool]:
    """File a report. Returns it and whether it is new: reporting the same
    thing again while the first report is open returns that report."""
    if not await is_org_member(user.id, body.org_id, db):
        raise _NOT_FOUND
    target_user_id, snapshot, context = await _resolve_target(request, body, user, db)
    if target_user_id == user.id:
        raise HTTPException(status_code=400, detail="You can't report yourself or your own content")

    existing = (await db.execute(select(ContentReport).where(
        ContentReport.org_id == body.org_id,
        ContentReport.target_type == body.target_type,
        ContentReport.target_uuid == body.target_uuid,
        ContentReport.reporter_user_id == user.id,
        ContentReport.status == "open",
    ))).scalars().first()
    if existing is not None:
        return created_view(existing), False

    enforce_report_rate(user.id)
    report = ContentReport(
        report_uuid=f"report_{uuid4()}",
        org_id=body.org_id,
        reporter_user_id=user.id,
        target_type=body.target_type,
        target_uuid=body.target_uuid,
        target_user_id=target_user_id,
        reason=body.reason,
        details=(body.details or "").strip() or None,
        content_snapshot=snapshot,
        context=context,
        status="open",
        creation_date=now_iso(),
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    await _notify_reviewers(report, user, db)
    return created_view(report), True


# ---------------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------------


async def list_reports(
    org_id: int,
    status: StatusFilter,
    page: int,
    limit: int,
    user: User,
    db: AsyncSession,
) -> dict:
    await require_org_moderator(user.id, org_id, db)
    # Reports about the caller are for the other admins: who filed them stays private.
    where = [
        ContentReport.org_id == org_id,
        or_(ContentReport.target_user_id.is_(None), ContentReport.target_user_id != user.id),  # type: ignore[union-attr]
    ]
    if status != "all":
        where.append(ContentReport.status == status)
    total = (await db.execute(select(func.count(ContentReport.id)).where(*where))).scalar() or 0
    rows = (await db.execute(
        select(ContentReport).where(*where)
        .order_by(ContentReport.id.desc())  # type: ignore[union-attr]
        .offset((page - 1) * limit)
        .limit(limit)
    )).scalars().all()
    return {"items": await serialize_reports(list(rows), db), "total": total}


async def _remove_target(request: Request, report: ContentReport, user: User, db: AsyncSession) -> None:
    """Delete what was reported through the same paths admins already use.
    Content that is already gone counts as removed."""
    try:
        if report.target_type == "discussion":
            from src.services.communities.discussions import delete_discussion

            await delete_discussion(request, report.target_uuid, user, db)
        elif report.target_type == "comment":
            from src.services.communities.comments import delete_comment

            await delete_comment(request, report.target_uuid, user, db)
        elif report.target_type == "message":
            await _remove_message(report, db)
    except HTTPException as e:
        if e.status_code != 404:
            raise


async def _remove_message(report: ContentReport, db: AsyncSession) -> None:
    messaging = get_ee_module("ee.services.messaging.messaging")
    if messaging is None:
        return
    msg = (await db.execute(select(Message).where(
        Message.message_uuid == report.target_uuid, Message.org_id == report.org_id
    ))).scalars().first()
    if msg is None or msg.deleted_at is not None:
        return
    conv = await db.get(Conversation, msg.conversation_id)
    await messaging.soft_delete_message(msg, conv, db)


async def update_report(
    request: Request, report_uuid: str, body: ReportUpdate, user: User, db: AsyncSession
) -> dict:
    report = (await db.execute(
        select(ContentReport).where(ContentReport.report_uuid == report_uuid)
    )).scalars().first()
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    await require_org_moderator(user.id, report.org_id, db)
    if report.target_user_id == user.id:
        # A report about an admin is settled by another admin.
        raise HTTPException(status_code=403, detail="Another admin has to review reports about you")

    if body.remove_content and report.target_type != "user":
        await _remove_target(request, report, user, db)

    # Acting on one report settles every open report about the same thing.
    now = now_iso()
    note = (body.note or "").strip() or None
    siblings = (await db.execute(select(ContentReport).where(
        ContentReport.org_id == report.org_id,
        ContentReport.target_type == report.target_type,
        ContentReport.target_uuid == report.target_uuid,
        ContentReport.status == "open",
        ContentReport.id != report.id,
    ))).scalars().all()
    for r in [report, *siblings]:
        r.status = body.status
        r.resolution_note = note
        r.resolved_by_user_id = user.id
        r.resolved_at = now
        db.add(r)
    await db.commit()
    await db.refresh(report)
    audit_event(
        request, action=f"report.{body.status}", org_id=report.org_id, actor=user,
        target_type="report", target_id=report.report_uuid,
        details={
            "target_type": report.target_type,
            "target_uuid": report.target_uuid,
            "content_removed": body.remove_content and report.target_type != "user",
            "reports_closed": 1 + len(siblings),
        },
    )
    return (await serialize_reports([report], db))[0]
