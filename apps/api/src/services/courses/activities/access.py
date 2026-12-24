"""One gate for "may this caller consume this activity".

Reading a course is not the same as being allowed every activity in it: an
activity can be unpublished, behind a paid offer, locked to a user group, or
in a chapter the course's drip schedule hasn't released yet.
Every path that hands out activity content or its files (the activity read,
the chapter tree, media streams, ``/content`` files, trail progress,
assignments) must go through here, or the files become a way around the
checks the activity read itself applies.
"""

from typing import Literal

from fastapi import HTTPException, Request
from sqlalchemy import String, cast
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.ee_hooks import check_ee_activity_paid_access
from src.db.courses.activities import Activity, ActivityRead
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter
from src.db.courses.courses import Course
from src.db.users import AnonymousUser
from src.security.auth import resolve_acting_user_id
from src.security.rbac.resource_access import (
    AccessAction,
    AccessContext,
    check_resource_access,
)
from src.services.courses.drip import chapter_drip_state
from src.services.courses.locks import (
    batch_accessible_restricted_uuids,
    is_locked_for_user,
    is_org_admin,
)

ReaderState = Literal["ok", "draft", "unpaid", "locked"]


async def can_edit_course(request: Request, course_uuid: str, current_user, db_session: AsyncSession) -> bool:
    decision = await check_resource_access(
        request, db_session, current_user, course_uuid, AccessAction.UPDATE,
        raise_on_deny=False,
    )
    return decision.allowed


def _lock_uuids(activity: Activity, course: Course, parent_chapter: Chapter | None) -> list[str]:
    """What a user group may be linked to that opens this activity's locks."""
    uuids = [course.course_uuid]
    if (activity.lock_type or "public") == "restricted":
        uuids.append(activity.activity_uuid)
    if parent_chapter and (parent_chapter.lock_type or "public") == "restricted":
        uuids.append(parent_chapter.chapter_uuid)
    return uuids


async def load_lock_access(
    rows: list[tuple[Activity, Course, Chapter | None]], current_user, db_session: AsyncSession
) -> None:
    """Ask which locks the user's groups open for many activities at once, so
    ``verify_activity_reader_access`` finds each answer in the session memo."""
    if rows and not isinstance(current_user, AnonymousUser):
        await batch_accessible_restricted_uuids(
            resolve_acting_user_id(current_user),
            [uuid for row in rows for uuid in _lock_uuids(*row)],
            db_session,
        )


async def apply_activity_lock(
    activity_read: ActivityRead,
    activity: Activity,
    course: Course,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> None:
    """Enforce chapter/activity lock_type and the drip schedule on a
    single-activity read.

    Admins/maintainers bypass. A usergroup attached at the course level also
    unlocks every restricted chapter/activity inside that course (same
    inheritance rule as the TOC read). For everyone else, if either the
    activity or its parent chapter is locked, or the chapter isn't released
    yet, we scrub content/details and set ``is_locked=True`` so the client
    renders a gate instead of an empty page.
    """
    is_anon = isinstance(current_user, AnonymousUser)
    acting_user_id = resolve_acting_user_id(current_user)
    admin = False if is_anon else await is_org_admin(acting_user_id, course.org_id, db_session)
    if admin:
        return

    # Caller may have already fetched the parent chapter (e.g. via the editor
    # bootstrap join); only run the extra query when it wasn't supplied.
    if parent_chapter is not None:
        parent_chapter_row = parent_chapter
    else:
        parent_chapter_row = (await db_session.execute(
            select(Chapter)
            .join(ChapterActivity, ChapterActivity.chapter_id == Chapter.id)  # type: ignore
            .where(ChapterActivity.activity_id == activity.id)
        )).scalars().first()

    check_uuids = _lock_uuids(activity, course, parent_chapter_row)

    accessible: set[str] = set()
    if not is_anon:
        accessible = await batch_accessible_restricted_uuids(
            acting_user_id, check_uuids, db_session
        )

    # Course-level usergroup membership unlocks every lock below it (but not
    # the drip schedule, checked last).
    course_grants_access = course.course_uuid in accessible

    chapter_locked = False
    if parent_chapter_row and not course_grants_access:
        chapter_locked = await is_locked_for_user(
            parent_chapter_row.lock_type,
            parent_chapter_row.chapter_uuid,
            course.org_id,
            current_user,
            db_session,
            accessible_restricted_uuids=accessible,
            is_admin=admin,
        )

    activity_locked = chapter_locked or (not course_grants_access and await is_locked_for_user(
        activity.lock_type,
        activity.activity_uuid,
        course.org_id,
        current_user,
        db_session,
        accessible_restricted_uuids=accessible,
        is_admin=admin,
    ))

    if not activity_locked and parent_chapter_row:
        drip = await chapter_drip_state(course, parent_chapter_row, current_user, db_session)
        if drip is not None and drip.locked:
            activity_locked = True
            activity_read.drip_unlock_at = drip.unlock_at_iso
            activity_read.drip_reason = drip.reason.value if drip.reason else None

    if activity_locked:
        activity_read.content = {}
        activity_read.details = None
        activity_read.is_locked = True


async def _reader_state(
    request: Request,
    activity_read: ActivityRead,
    activity: Activity,
    course: Course,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> ReaderState:
    """Classify ``current_user``'s access to ``activity``; applies the lock
    scrub to ``activity_read`` as a side effect so both callers share it.

    Anyone who can edit the course passes: they manage its paid and locked
    content (editor, grading, test runs) and can rewrite it anyway."""
    if not activity.published:
        return "ok" if await can_edit_course(request, course.course_uuid, current_user, db_session) else "draft"
    paid = await check_ee_activity_paid_access(request, activity.id, current_user, db_session)
    content, details = activity_read.content, activity_read.details
    await apply_activity_lock(
        activity_read, activity, course, current_user, db_session, parent_chapter=parent_chapter
    )
    if paid and not activity_read.is_locked:
        return "ok"
    # Only reached for a gated activity, so ungated reads skip the extra check.
    if await can_edit_course(request, course.course_uuid, current_user, db_session):
        activity_read.content, activity_read.details = content, details
        activity_read.is_locked = False
        activity_read.drip_unlock_at = activity_read.drip_reason = None
        return "ok"
    if not paid:
        return "unpaid"
    return "locked"


async def verify_activity_reader_access(
    request: Request,
    activity: Activity,
    course: Course,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> None:
    """Raise unless ``current_user`` may consume ``activity``.

    401/403 when the course itself can't be read, 404 for an unpublished
    activity the caller can't edit, 402 when the course is paid and unpaid
    for, 403 when a chapter/activity lock applies. Course editors pass the
    draft, paywall and lock checks.
    """
    decision = await check_resource_access(
        request, db_session, current_user, course.course_uuid,
        AccessAction.READ, AccessContext.PUBLIC_VIEW, raise_on_deny=False,
    )
    if not decision.allowed:
        if isinstance(current_user, AnonymousUser):
            raise HTTPException(status_code=401, detail="Authentication required")
        raise HTTPException(status_code=403, detail=decision.reason)

    state = await _reader_state(
        request, ActivityRead.model_validate(activity), activity, course, current_user, db_session,
        parent_chapter=parent_chapter,
    )
    if state == "draft":
        raise HTTPException(status_code=404, detail="Activity not found")
    if state == "unpaid":
        raise HTTPException(status_code=402, detail="This activity requires a purchase")
    if state == "locked":
        raise HTTPException(status_code=403, detail="This activity is locked")


async def verify_activity_reader_access_by_uuid(
    request: Request,
    activity_uuid: str,
    current_user,
    db_session: AsyncSession,
    *,
    course_uuid: str | None = None,
    files: bool = False,
) -> tuple[Activity, Course]:
    """Load the activity and its course, then run the reader gate.

    When ``course_uuid`` is given the activity must belong to that course, so a
    path like ``courses/{c}/activities/{a}`` can't mix one course's grant with
    another course's activity.

    ``files`` is for the activity's stored files only: they also open for
    whoever may read another activity of the course that now shows them.
    """
    # The parent chapter rides along for the lock check, saving it a query.
    row = (await db_session.execute(
        select(Activity, Course, Chapter)
        .join(Course, Course.id == Activity.course_id)  # type: ignore[arg-type]
        .outerjoin(ChapterActivity, ChapterActivity.activity_id == Activity.id)  # type: ignore[arg-type]
        .outerjoin(Chapter, Chapter.id == ChapterActivity.chapter_id)  # type: ignore[arg-type]
        .where(Activity.activity_uuid == activity_uuid)
    )).first()
    if not row:
        if files and course_uuid is not None:
            return await verify_moved_files_access(request, activity_uuid, course_uuid, current_user, db_session)
        raise HTTPException(status_code=404, detail="Activity not found")
    activity, course, parent_chapter = row
    if course_uuid is not None and course.course_uuid != course_uuid:
        raise HTTPException(status_code=404, detail="Activity not found")
    await verify_activity_reader_access(
        request, activity, course, current_user, db_session, parent_chapter=parent_chapter
    )
    return activity, course


async def verify_moved_files_access(
    request: Request, activity_uuid: str, course_uuid: str, current_user, db_session: AsyncSession
) -> tuple[Activity, Course]:
    """The files of an activity taken out of its course: when lessons are
    merged, its pictures and videos show on another page while they stay
    stored under its own uuid. They open for whoever may read a page of the
    same course that shows them, and for nobody else. Returns that page."""
    missing = HTTPException(status_code=404, detail="Activity not found")
    kept = (await db_session.execute(
        select(Activity.extra_metadata).where(
            Activity.activity_uuid == activity_uuid, Activity.course_id == None  # noqa: E711
        )
    )).first()
    removed = ((kept[0] if kept else None) or {}).get("removed") or {}
    if removed.get("course_uuid") != course_uuid:
        raise missing
    pages = (await db_session.execute(
        select(Activity, Course)
        .join(Course, Course.id == Activity.course_id)  # type: ignore[arg-type]
        .where(Course.course_uuid == course_uuid, cast(Activity.content, String).contains(activity_uuid))
        .order_by(Activity.id)  # type: ignore[arg-type]
        .limit(5)
    )).all()
    for page, course in pages:
        try:
            await verify_activity_reader_access(request, page, course, current_user, db_session)
        except HTTPException as refused:
            missing = refused
            continue
        return page, course
    raise missing


async def redact_activity_for_reader(
    request: Request,
    activity_read: ActivityRead,
    activity: Activity,
    course: Course,
    current_user,
    db_session: AsyncSession,
    *,
    parent_chapter: Chapter | None = None,
) -> ActivityRead:
    """Same policy as ``verify_activity_reader_access`` for a read that still
    answers: drafts 404, unpaid content is replaced by a paywall marker, locked
    content is scrubbed with ``is_locked`` set. The caller has already checked
    course READ."""
    state = await _reader_state(
        request, activity_read, activity, course, current_user, db_session, parent_chapter=parent_chapter
    )
    if state == "draft":
        raise HTTPException(status_code=404, detail="Activity not found")
    if state == "unpaid":
        activity_read.content = {"paid_access": False}
        activity_read.details = None
    elif not activity_read.is_locked:
        # Conditional blocks and variables resolve per reader, server side,
        # so hidden blocks never leave the API. Editors keep the raw doc.
        from src.services.courses.activities.dynamic_context import render_for_reader

        activity_read.content = await render_for_reader(
            request, activity_read.content, course=course, current_user=current_user,
            db_session=db_session, activity_name=activity.name, activity_uuid=activity.activity_uuid,
        )
    return activity_read
