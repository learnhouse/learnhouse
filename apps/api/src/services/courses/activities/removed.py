"""Taking a lesson out of its course so that it can be put back.

``delete_activity`` drops the row and its files for good. A lesson removed
here leaves the course the same way for everyone (no course and no chapter
hold it, so no outline, search, count or page shows it), but the row, its
versions, comments and files stay for ``KEEP_DAYS``, so one call puts it back
where it was, with the progress learners had in it.

Only lessons that live in the activity row are kept like this. An assignment,
a SCORM package or a live session has records of its own tied to the course:
those are deleted as before.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import String, cast, delete, func
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.ee_hooks import audit_event, notify_ee_course_content_changed
from src.db.course_embeddings import CourseEmbedding
from src.db.courses.activities import Activity, ActivityTypeEnum
from src.db.courses.activity_versions import ActivityVersion
from src.db.courses.chapter_activities import ChapterActivity
from src.db.courses.chapters import Chapter
from src.db.courses.course_chapters import CourseChapter
from src.db.courses.courses import Course
from src.db.trail_steps import TrailStep
from src.db.users import AnonymousUser, PublicUser
from src.security.auth import resolve_acting_user_id
from src.security.rbac import AccessAction, check_resource_access
from src.services.content_index import enqueue_course

logger = logging.getLogger(__name__)

KEEP_DAYS = 30
META = "removed"
RECOVERABLE = frozenset({
    ActivityTypeEnum.TYPE_DYNAMIC, ActivityTypeEnum.TYPE_VIDEO, ActivityTypeEnum.TYPE_DOCUMENT,
    ActivityTypeEnum.TYPE_PLAY, ActivityTypeEnum.TYPE_CUSTOM,
})
_STEP_FIELDS = ("complete", "teacher_verified", "grade", "data", "trailrun_id", "trail_id", "org_id", "user_id", "creation_date", "update_date")


def is_recoverable(activity: Activity) -> bool:
    return activity.activity_type in RECOVERABLE


async def learners_in(db: AsyncSession, activity_ids: list[int]) -> dict[int, int]:
    """How many learners completed each of these activities."""
    if not activity_ids:
        return {}
    rows = await db.execute(
        select(TrailStep.activity_id, func.count(func.distinct(TrailStep.user_id)))
        .where(TrailStep.activity_id.in_(activity_ids), TrailStep.complete == True)  # type: ignore[attr-defined]  # noqa: E712
        .group_by(TrailStep.activity_id)
    )
    return {activity_id: int(n) for activity_id, n in rows.all()}


async def recently_removed(db: AsyncSession, course: Course, limit: int = 20) -> list[Activity]:
    """Lessons taken out of this course that can still be put back, newest first."""
    rows = (
        await db.execute(
            select(Activity).where(Activity.org_id == course.org_id, Activity.course_id == None).limit(500)  # noqa: E711
        )
    ).scalars().all()
    of_course = [
        (kept.get("at") or "", a) for a in rows
        if (kept := (a.extra_metadata or {}).get(META) or {}).get("course_uuid") == course.course_uuid
    ]
    return [a for _at, a in sorted(of_course, key=lambda x: x[0], reverse=True)[:limit]]


async def course_removed_from(db: AsyncSession, activity: Activity) -> Course | None:
    """The course a removed lesson can be put back in."""
    kept = (activity.extra_metadata or {}).get(META) or {}
    if activity.course_id or not kept.get("course_uuid"):
        return None
    return (
        await db.execute(
            select(Course).where(Course.course_uuid == kept["course_uuid"], Course.org_id == activity.org_id)
        )
    ).scalars().first()


async def remove_activity(
    request: Request, activity_uuid: str, current_user: PublicUser | AnonymousUser, db: AsyncSession
) -> Activity:
    """Take one lesson out of its course, kept for KEEP_DAYS."""
    activity = (await db.execute(select(Activity).where(Activity.activity_uuid == activity_uuid))).scalars().first()
    course = await db.get(Course, activity.course_id) if activity and activity.course_id else None
    if activity is None or course is None:
        raise HTTPException(status_code=404, detail="Activity not found")
    await check_resource_access(request, db, current_user, course.course_uuid, AccessAction.DELETE)
    if not is_recoverable(activity):
        raise HTTPException(status_code=400, detail="This kind of activity can only be deleted for good")

    link = (
        await db.execute(select(ChapterActivity).where(ChapterActivity.activity_id == activity.id))
    ).scalars().first()
    chapter = await db.get(Chapter, link.chapter_id) if link else None
    steps = (await db.execute(select(TrailStep).where(TrailStep.activity_id == activity.id))).scalars().all()
    activity.extra_metadata = {
        **(activity.extra_metadata or {}),
        META: {
            "at": datetime.now(timezone.utc).isoformat(),
            "by": resolve_acting_user_id(current_user),
            "course_id": course.id,
            "course_uuid": course.course_uuid,
            "chapter_uuid": chapter.chapter_uuid if chapter else None,
            "order": link.order if link else None,
            "steps": [{k: getattr(s, k) for k in _STEP_FIELDS} for s in steps],
        },
    }
    activity.course_id = None  # type: ignore[assignment]
    db.add(activity)
    await db.execute(delete(ChapterActivity).where(ChapterActivity.activity_id == activity.id))  # type: ignore[arg-type]
    await db.execute(delete(TrailStep).where(TrailStep.activity_id == activity.id))  # type: ignore[arg-type]
    await db.execute(delete(CourseEmbedding).where(CourseEmbedding.activity_id == activity.id))  # type: ignore[arg-type]
    await db.commit()
    audit_event(
        request, action="activity.deleted", org_id=activity.org_id, actor=current_user,
        target_type="activity", target_id=activity.activity_uuid, target_name=activity.name,
        details={"course_uuid": course.course_uuid, "course_name": course.name, "kept_days": KEEP_DAYS},
    )
    notify_ee_course_content_changed(course.id)
    await purge_removed(activity.org_id, db)
    return activity


async def restore_activity(
    request: Request, activity_uuid: str, org_id: int, current_user: PublicUser | AnonymousUser, db: AsyncSession
) -> tuple[Activity, Course]:
    """Put a removed lesson back where it was (its chapter's end when the
    chapter changed, the course's last chapter when it is gone)."""
    activity = (
        await db.execute(select(Activity).where(
            Activity.activity_uuid == activity_uuid, Activity.org_id == org_id, Activity.course_id == None,  # noqa: E711
        ))
    ).scalars().first()
    kept: dict[str, Any] = ((activity.extra_metadata or {}).get(META) or {}) if activity else {}
    course = (
        await db.execute(select(Course).where(Course.course_uuid == kept.get("course_uuid"), Course.org_id == org_id))
    ).scalars().first() if kept else None
    if activity is None or course is None:
        raise HTTPException(status_code=404, detail="There is no removed activity with this id to put back")
    await check_resource_access(request, db, current_user, course.course_uuid, AccessAction.UPDATE)

    chapters = (
        await db.execute(
            select(Chapter)
            .join(CourseChapter, CourseChapter.chapter_id == Chapter.id)  # type: ignore[arg-type]
            .where(CourseChapter.course_id == course.id)
            .order_by(CourseChapter.order)  # type: ignore[arg-type]
        )
    ).scalars().all()
    if not chapters:
        raise HTTPException(status_code=409, detail="The course has no chapter left to put this activity in")
    chapter = next((c for c in chapters if c.chapter_uuid == kept.get("chapter_uuid")), chapters[-1])
    links = list((
        await db.execute(
            select(ChapterActivity).where(ChapterActivity.chapter_id == chapter.id).order_by(ChapterActivity.order)  # type: ignore[arg-type]
        )
    ).scalars().all())
    order = kept.get("order")
    same = chapter.chapter_uuid == kept.get("chapter_uuid") and isinstance(order, int)
    place = order if same else (links[-1].order + 1 if links else 1)
    if any(x.order == place for x in links):
        # Something took its place: it and what follows make room.
        for x in links:
            if x.order >= place:
                x.order += 1
                db.add(x)
    now = str(datetime.now())
    db.add(ChapterActivity(
        order=place, chapter_id=chapter.id, activity_id=activity.id, course_id=course.id, org_id=course.org_id,
        creation_date=now, update_date=now,
    ))
    activity.course_id = course.id  # type: ignore[assignment]
    activity.extra_metadata = {k: v for k, v in (activity.extra_metadata or {}).items() if k != META}
    db.add(activity)
    try:
        async with db.begin_nested():
            await _restore_steps(db, activity, course, kept.get("steps") or [])
    except SQLAlchemyError:  # losing a tick must not keep the lesson out
        logger.warning("could not restore the progress of %s", activity.activity_uuid, exc_info=True)
    await db.commit()
    audit_event(
        request, action="activity.restored", org_id=activity.org_id, actor=current_user,
        target_type="activity", target_id=activity.activity_uuid, target_name=activity.name,
        details={"course_uuid": course.course_uuid, "course_name": course.name},
    )
    await enqueue_course(course.id, db)
    notify_ee_course_content_changed(course.id)
    return activity, course


async def _restore_steps(db: AsyncSession, activity: Activity, course: Course, steps: list[dict[str, Any]]) -> None:
    """The progress learners had, for those who still have theirs in the course."""
    from src.db.trail_runs import TrailRun

    if not steps:
        return
    runs = {
        run.id: run for run in (
            await db.execute(select(TrailRun).where(
                TrailRun.id.in_({s["trailrun_id"] for s in steps}), TrailRun.course_id == course.id,  # type: ignore[union-attr]
            ))
        ).scalars()
    }
    for step in steps:
        run = runs.get(step["trailrun_id"])
        if run is not None and run.user_id == step["user_id"]:
            db.add(TrailStep(**{
                **{k: step.get(k) for k in _STEP_FIELDS}, "org_id": course.org_id, "trail_id": run.trail_id,
                "activity_id": activity.id, "course_id": course.id,
            }))


async def _kept_apart(db: AsyncSession, org_id: int | None = None) -> list[tuple[int, dict[str, Any]]]:
    """The removed lessons of an organization (or all), as (id, what was kept)."""
    query = select(Activity.id, Activity.extra_metadata).where(Activity.course_id == None).order_by(Activity.id)  # type: ignore[arg-type]  # noqa: E711
    if org_id is not None:
        query = query.where(Activity.org_id == org_id)
    return [(id_, meta[META]) for id_, meta in (await db.execute(query)).all() if (meta or {}).get(META)]


async def _shows_elsewhere(db: AsyncSession, activity: Activity, course_id: int | None) -> bool:
    """Whether another page of the organization, or a version one of the
    course's pages can go back to, shows this lesson's pictures or files."""
    page = select(Activity.id).where(
        Activity.org_id == activity.org_id, Activity.id != activity.id,
        cast(Activity.content, String).contains(activity.activity_uuid),
    )
    version = (
        select(ActivityVersion.id)
        .join(Activity, Activity.id == ActivityVersion.activity_id)  # type: ignore[arg-type]
        .where(
            Activity.course_id == course_id, Activity.id != activity.id,
            cast(ActivityVersion.content, String).contains(activity.activity_uuid),
        )
    )
    for query in (page, version):
        if (await db.execute(query.limit(1))).first():
            return True
    return False


async def purge_removed(org_id: int, db: AsyncSession) -> int:
    """Delete for good what was removed more than KEEP_DAYS ago. A lesson
    whose pictures or files now show on another page is kept with them."""
    from src.db.organizations import Organization
    from src.services.courses.transfer.storage_utils import delete_storage_directory

    before = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    try:
        old = [(id_, kept) for id_, kept in await _kept_apart(db, org_id) if kept.get("at", before) < before]
        if not old:
            return 0
        org = await db.get(Organization, org_id)
        folders = []
        for id_, kept in old:
            activity = await db.get(Activity, id_)
            if activity is None or await _shows_elsewhere(db, activity, kept.get("course_id")):
                continue
            uuid = activity.activity_uuid
            # Only while it is still out: someone may be putting it back now.
            done = await db.execute(
                delete(Activity).where(Activity.id == id_, Activity.course_id == None)  # type: ignore[arg-type]  # noqa: E711
            )
            if done.rowcount:  # type: ignore[attr-defined]
                folders.append(f"content/orgs/{org.org_uuid}/courses/{kept.get('course_uuid')}/activities/{uuid}")  # type: ignore[union-attr]
        await db.commit()
        # After the commit: a failed one must not leave lessons without files.
        for folder in folders:
            await asyncio.to_thread(delete_storage_directory, folder)
        return len(folders)
    except Exception:  # tidying up must never fail the change that started it
        logger.warning("could not purge removed activities of org %s", org_id, exc_info=True)
        await db.rollback()
        return 0


async def purge_all_removed(db: AsyncSession) -> int:
    """``purge_removed`` for every organization that has something kept: an
    organization that never removes another lesson is tidied up too."""
    orgs = (await db.execute(
        select(Activity.org_id).where(Activity.course_id == None).distinct()  # noqa: E711
    )).scalars().all()
    return sum([await purge_removed(org_id, db) for org_id in orgs])


async def forget_course(course: Course, db: AsyncSession) -> None:
    """The course is being deleted: what was taken out of it goes with it
    (its files are in the course's folder). The caller commits."""
    ids = [id_ for id_, kept in await _kept_apart(db, course.org_id) if kept.get("course_uuid") == course.course_uuid]
    if ids:
        await db.execute(delete(Activity).where(Activity.id.in_(ids)))  # type: ignore[union-attr]


async def forget_user(user_id: int, db: AsyncSession) -> None:
    """The account is being deleted: drop its progress kept with removed
    lessons. The caller commits."""
    for id_, kept in await _kept_apart(db):
        steps = [s for s in kept.get("steps") or [] if s.get("user_id") != user_id]
        if len(steps) == len(kept.get("steps") or []) and kept.get("by") != user_id:
            continue
        activity = await db.get(Activity, id_)
        if activity is not None:
            by = None if kept.get("by") == user_id else kept.get("by")
            activity.extra_metadata = {**(activity.extra_metadata or {}), META: {**kept, "steps": steps, "by": by}}
            db.add(activity)
