"""Clean-up of lessons that were taken out of their course but kept for a while.

Such a lesson is in no course and no chapter, so nothing shows it, and its row
says where it was. It is deleted for good after ``KEEP_DAYS``, or with its
course; the progress kept with it goes with the learner's account.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import String, cast, delete
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.courses.activities import Activity
from src.db.courses.activity_versions import ActivityVersion
from src.db.courses.courses import Course

logger = logging.getLogger(__name__)

KEEP_DAYS = 30
META = "removed"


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
