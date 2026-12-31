"""What group members do: course progress and last activity, by person."""

from __future__ import annotations

from datetime import date
from typing import Iterable

from sqlalchemy import case, func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.users import User


async def course_progress(db: AsyncSession, org_id: int, course_uuid: str) -> dict[int, tuple[int, bool]]:
    """{user_id: (progress %, completed)} for everyone enrolled in a course of the org."""
    from src.db.courses.activities import Activity
    from src.db.courses.courses import Course
    from src.db.trail_runs import StatusEnum, TrailRun
    from src.db.trail_steps import TrailStep

    course = (await db.execute(
        select(Course).where(Course.course_uuid == course_uuid, Course.org_id == org_id)
    )).scalars().first()
    if course is None:
        return {}
    total = int((await db.execute(select(func.count(Activity.id)).where(Activity.course_id == course.id))).scalar() or 0)
    runs = (await db.execute(select(TrailRun.user_id, TrailRun.status).where(TrailRun.course_id == course.id))).all()
    done = dict((await db.execute(
        select(TrailStep.user_id, func.sum(case((TrailStep.complete == True, 1), else_=0)))  # noqa: E712
        .where(TrailStep.course_id == course.id).group_by(TrailStep.user_id)
    )).all())
    out: dict[int, tuple[int, bool]] = {}
    for user_id, status in runs:
        d = min(int(done.get(user_id) or 0), total) if total else 0
        completed = str(getattr(status, "value", status)) == StatusEnum.STATUS_COMPLETED.value or (total > 0 and d >= total)
        pct = 100 if completed else (round(d / total * 100) if total else 0)
        out[user_id] = (pct, completed)
    return out


async def last_active(db: AsyncSession, org_id: int) -> dict[int, date]:
    from src.db.user_activity import UserActivityDay

    return dict((await db.execute(
        select(UserActivityDay.user_id, func.max(UserActivityDay.activity_date))
        .where(UserActivityDay.org_id == org_id).group_by(UserActivityDay.user_id)
    )).all())


async def on_email_domains(db: AsyncSession, members: set[int], domains: Iterable[str], *, proven_only: bool = False) -> set[int]:
    """Members whose email address is on one of ``domains``. ``proven_only``:
    only addresses their owner has proven (anyone can sign up as
    someone@school.edu on a self-hosted install)."""
    if not members:
        return set()
    wanted = set(domains)
    rows = (await db.execute(
        select(User.id, User.email, User.email_verified, User.email_verified_at).where(User.id.in_(list(members)))  # type: ignore[union-attr]
    )).all()
    return {
        uid for uid, email, verified, verified_at in rows
        if email and email.rsplit("@", 1)[-1].lower() in wanted
        and (not proven_only or (verified and verified_at != ""))
    }
