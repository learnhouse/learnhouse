from datetime import datetime
from typing import List, Optional
from uuid import uuid4
from sqlalchemy import and_, text
from sqlmodel import select, func, delete as sql_delete
from sqlmodel.ext.asyncio.session import AsyncSession
from src.db.courses.chapter_activities import ChapterActivity
from fastapi import HTTPException, Request, status
from src.db.courses.activities import Activity, ActivityTypeEnum
from src.db.courses.chapters import Chapter
from src.db.courses.courses import Course
from src.db.trail_runs import TrailRun, TrailRunRead
from src.db.trail_steps import TrailStep
from src.db.trails import Trail, TrailCreate, TrailRead
from src.db.users import AnonymousUser, PublicUser
from src.services.courses.certifications import (
    check_course_completion_and_create_certificate,
    is_course_fully_completed,
    sync_trailrun_status,
)
from src.services.analytics.analytics import track
from src.services.analytics import events as analytics_events
from src.services.audit.audit import record_audit_event
from src.db.user_audit_events import UserAuditEventType
from src.services.webhooks.dispatch import dispatch_webhooks
from src.core.ee_hooks import notify_ee_learner_progress
from src.security.rbac import check_resource_access, AccessAction
from src.security.org_auth import require_org_membership
from src.services.courses.activities.access import verify_activity_reader_access
from src.services.courses.activities.play_link import play_is_available


async def _build_trail_read(
    trail: Trail,
    trail_runs_raw: List[TrailRun],
    db_session: AsyncSession,
    user_id: Optional[int] = None,
    with_course_info: bool = True,
) -> TrailRead:
    """Build a TrailRead with all nested data using batch queries instead of N+1 loops."""
    if not trail_runs_raw:
        return TrailRead(**trail.model_dump(), runs=[])

    trail_run_ids = [tr.id for tr in trail_runs_raw]
    course_ids = list({tr.course_id for tr in trail_runs_raw})

    # Batch fetch all courses needed
    course_map: dict[int, Course] = {}
    if course_ids:
        courses = (await db_session.execute(
            select(Course).where(Course.id.in_(course_ids))  # type: ignore
        )).scalars().all()
        course_map = {c.id: c for c in courses}

    # Batch count the activities of each run's course and the completed ones.
    # Only published activities count, as in is_course_fully_completed: a draft
    # is never shown to the learner, so it can't hold their progress back.
    step_counts: dict[int, tuple[int, int]] = {}
    if with_course_info:
        rows = (await db_session.execute(
            select(
                TrailRun.id,
                func.count(func.distinct(ChapterActivity.activity_id)),
                func.count(func.distinct(TrailStep.activity_id)),
            )
            .join(ChapterActivity, ChapterActivity.course_id == TrailRun.course_id)  # type: ignore[arg-type]
            .join(Activity, Activity.id == ChapterActivity.activity_id)  # type: ignore[arg-type]
            .outerjoin(TrailStep, and_(
                TrailStep.trailrun_id == TrailRun.id,  # type: ignore[arg-type]
                TrailStep.activity_id == ChapterActivity.activity_id,  # type: ignore[arg-type]
                TrailStep.complete == True,  # type: ignore[arg-type]  # noqa: E712
            ))
            .where(TrailRun.id.in_(trail_run_ids), Activity.published == True)  # type: ignore[union-attr]  # noqa: E712
            .group_by(TrailRun.id)  # type: ignore[arg-type]
        )).all()
        step_counts = {run_id: (total, done) for run_id, total, done in rows}

    # Batch fetch all trail steps for these trail runs
    steps_statement = select(TrailStep).where(
        TrailStep.trailrun_id.in_(trail_run_ids)  # type: ignore
    )
    if user_id is not None:
        steps_statement = steps_statement.where(TrailStep.user_id == user_id)
    all_steps = (await db_session.execute(steps_statement)).scalars().all()

    # Group steps by trailrun_id
    steps_by_run: dict[int, list[TrailStep]] = {}
    for step in all_steps:
        steps_by_run.setdefault(step.trailrun_id, []).append(step)

    # Also fetch courses referenced by trail steps (may overlap with trail_run courses)
    step_course_ids = list({s.course_id for s in all_steps} - set(course_map.keys()))
    if step_course_ids:
        extra_courses = (await db_session.execute(
            select(Course).where(Course.id.in_(step_course_ids))  # type: ignore
        )).scalars().all()
        for c in extra_courses:
            course_map[c.id] = c

    # Build trail runs
    trail_runs = []
    for tr in trail_runs_raw:
        course = course_map.get(tr.course_id)
        total_steps, completed_steps = step_counts.get(tr.id, (0, 0))  # type: ignore[arg-type]
        run = TrailRunRead(
            **tr.model_dump(),
            course=course.model_dump() if course else {},
            steps=[],
            course_total_steps=total_steps,
            course_completed_steps=completed_steps,
        )

        # Attach steps with course data (expunge to avoid dirty-tracking the data override)
        for step in steps_by_run.get(tr.id, []):
            db_session.expunge(step)
            step_course = course_map.get(step.course_id)
            step.data = {"course": step_course.model_dump() if step_course else None}
            run.steps.append(step)

        trail_runs.append(run)

    return TrailRead(**trail.model_dump(), runs=trail_runs)


def _trail_query(org_id: int, user_id: int):
    """The user's trail in an org. No unique index backs (user, org), so a
    legacy duplicate may exist: order by id so every reader gets the same one."""
    return (
        select(Trail)
        .where(Trail.org_id == org_id, Trail.user_id == user_id)
        .order_by(Trail.id)  # type: ignore[arg-type]
    )


async def _find_trail(db_session: AsyncSession, org_id: int, user_id: int) -> Optional[Trail]:
    return (await db_session.execute(_trail_query(org_id, user_id))).scalars().first()


async def lock_trail_creation(db_session: AsyncSession, org_id: int, user_id: int) -> None:
    """Serialize trail creation for one (user, org) until the transaction ends.

    Two parallel first visits used to both miss the select and both insert,
    leaving duplicate trails. A transaction-scoped advisory lock (Postgres
    only; other databases, the test SQLite included, have no concurrency to
    guard) makes the second caller wait for the first one's commit, after
    which its re-select finds the row."""
    if db_session.get_bind().dialect.name != "postgresql":
        return
    await db_session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"trail:{user_id}:{org_id}"},
    )


async def get_or_create_trail(
    db_session: AsyncSession, org_id: int, user_id: int, *, commit: bool = True
) -> Trail:
    """The user's trail in ``org_id``, created if missing, race-safe.

    ``commit=False`` flushes instead (the caller commits, and the lock is held
    until then). Does no permission check."""
    trail = await _find_trail(db_session, org_id, user_id)
    if trail is not None:
        return trail
    await lock_trail_creation(db_session, org_id, user_id)
    trail = await _find_trail(db_session, org_id, user_id)
    if trail is not None:
        return trail
    now = str(datetime.now())
    trail = Trail(
        org_id=org_id,
        user_id=user_id,
        trail_uuid=f"trail_{uuid4()}",
        creation_date=now,
        update_date=now,
    )
    db_session.add(trail)
    if commit:
        await db_session.commit()
        await db_session.refresh(trail)
    else:
        await db_session.flush()
    return trail


async def create_user_trail(
    request: Request,
    user: PublicUser | AnonymousUser,
    trail_object: TrailCreate,
    db_session: AsyncSession,
) -> Trail:
    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )

    if await _find_trail(db_session, trail_object.org_id, user.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Trail already exists",
        )

    await require_org_membership(user.id, trail_object.org_id, db_session)

    # A parallel call may have created it since: re-check under the lock.
    await lock_trail_creation(db_session, trail_object.org_id, user.id)
    if await _find_trail(db_session, trail_object.org_id, user.id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Trail already exists",
        )

    trail = Trail.model_validate(trail_object)

    trail.creation_date = str(datetime.now())
    trail.update_date = str(datetime.now())
    trail.org_id = trail_object.org_id
    # A trail belongs to the caller, whatever user_id the body carries.
    trail.user_id = user.id
    trail.trail_uuid = str(f"trail_{uuid4()}")

    # create trail
    db_session.add(trail)
    await db_session.commit()
    await db_session.refresh(trail)

    return trail


async def get_user_trails(
    request: Request,
    user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> TrailRead:
    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )

    statement = select(Trail).where(Trail.user_id == user.id).order_by(Trail.id)  # type: ignore[arg-type]
    trail = (await db_session.execute(statement)).scalars().first()

    if not trail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Trail not found"
        )

    statement = select(TrailRun).where(TrailRun.trail_id == trail.id)
    trail_runs_raw = (await db_session.execute(statement)).scalars().all()

    return await _build_trail_read(trail, list(trail_runs_raw), db_session)


async def check_trail_presence(
    org_id: int,
    user_id: int,
    request: Request,
    user: PublicUser,
    db_session: AsyncSession,
):
    """The user's trail in the org, created on first use. Creating one needs
    org membership (403 otherwise); an existing trail is returned as is."""
    trail = await _find_trail(db_session, org_id, user_id)
    if trail:
        return trail

    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )
    await require_org_membership(user.id, org_id, db_session)
    return await get_or_create_trail(db_session, org_id, user.id)


async def get_user_trail_with_orgid(
    request: Request, user: PublicUser | AnonymousUser, org_id: int, db_session: AsyncSession
) -> TrailRead:

    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )

    trail = await _find_trail(db_session, org_id, user.id)
    if trail is None:
        try:
            await require_org_membership(user.id, org_id, db_session)
        except HTTPException as e:
            if e.status_code != status.HTTP_403_FORBIDDEN:
                raise
            # A signed-in visitor who is not a member (or a member the org's
            # two-factor policy still blocks) has no progress here: an empty
            # trail, and nothing is created for them.
            return TrailRead(org_id=org_id, user_id=user.id, runs=[])
        trail = await get_or_create_trail(db_session, org_id, user.id)

    statement = select(TrailRun).where(TrailRun.trail_id == trail.id)
    trail_runs_raw = (await db_session.execute(statement)).scalars().all()

    return await _build_trail_read(trail, list(trail_runs_raw), db_session)


async def add_activity_to_trail(
    request: Request,
    user: PublicUser | AnonymousUser,
    activity_uuid: str,
    db_session: AsyncSession,
    *,
    completed_by_play: bool = False,
) -> TrailRead:
    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )

    # Activity and course in one round trip; the outer join keeps the distinct
    # "Course not found" answer for an activity whose course is gone.
    # The parent chapter rides along for the reader gate's lock check.
    statement = (
        select(Activity, Course, Chapter)
        .outerjoin(Course, Course.id == Activity.course_id)  # type: ignore[arg-type]
        .outerjoin(ChapterActivity, ChapterActivity.activity_id == Activity.id)  # type: ignore[arg-type]
        .outerjoin(Chapter, Chapter.id == ChapterActivity.chapter_id)  # type: ignore[arg-type]
        .where(Activity.activity_uuid == activity_uuid)
    )
    row = (await db_session.execute(statement)).first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Activity not found"
        )
    activity, course, parent_chapter = row

    # An assignment is completed by its submission/grading flow, never by a
    # learner self-marking it done.
    if activity.activity_type == ActivityTypeEnum.TYPE_ASSIGNMENT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Assignments are completed by submitting them",
        )
    # Likewise a play activity: passing the play completes it (EE calls this
    # with completed_by_play), the learner can't skip it by self-marking. When
    # the play can't be run (Plays unavailable, play gone) it can't block the
    # course either, so self-marking is allowed then.
    if (
        activity.activity_type == ActivityTypeEnum.TYPE_PLAY
        and not completed_by_play
        and await play_is_available(activity, db_session)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Plays are completed by passing them",
        )

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course not found"
        )

    # Completing an activity leads to the certificate: only an activity the
    # learner may actually consume (published, paid for, unlocked) counts.
    await verify_activity_reader_access(
        request, activity, course, user, db_session, parent_chapter=parent_chapter
    )

    trail = await check_trail_presence(
        org_id=course.org_id,
        user_id=user.id,
        request=request,
        user=user,
        db_session=db_session,
    )

    statement = select(TrailRun).where(
        TrailRun.trail_id == trail.id, TrailRun.course_id == course.id, TrailRun.user_id == user.id
    )
    trailrun = (await db_session.execute(statement)).scalars().first()

    if not trailrun:
        trailrun = TrailRun(
            trail_id=trail.id if trail.id is not None else 0,
            course_id=course.id if course.id is not None else 0,
            org_id=course.org_id,
            user_id=user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db_session.add(trailrun)
        # No refresh: the insert returns the id and the session keeps the rest
        # loaded across the commit (expire_on_commit=False).
        await db_session.commit()

    statement = select(TrailStep).where(
        TrailStep.trailrun_id == trailrun.id, TrailStep.activity_id == activity.id, TrailStep.user_id == user.id
    )
    trailstep = (await db_session.execute(statement)).scalars().first()

    is_new_completion = trailstep is None
    if is_new_completion:
        trailstep = TrailStep(
            trailrun_id=trailrun.id if trailrun.id is not None else 0,
            activity_id=activity.id if activity.id is not None else 0,
            course_id=course.id if course.id is not None else 0,
            trail_id=trail.id if trail.id is not None else 0,
            org_id=course.org_id,
            complete=True,
            teacher_verified=False,
            grade="",
            user_id=user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db_session.add(trailstep)
        await db_session.commit()

    # Only track on first completion to avoid duplicates on re-visits
    if is_new_completion:
        await track(
            event_name=analytics_events.ACTIVITY_COMPLETED,
            org_id=course.org_id,
            user_id=user.id,
            properties={
                "activity_uuid": activity_uuid,
                "course_uuid": course.course_uuid,
                "activity_type": activity.activity_type if activity.activity_type else "",
            },
        )
        await record_audit_event(
            event_type=UserAuditEventType.ACTIVITY_COMPLETED,
            user_id=user.id,
            org_id=course.org_id,
            target_uuid=activity_uuid,
            metadata={
                "course_uuid": course.course_uuid,
                "course_name": course.name,
                "activity_type": activity.activity_type or "",
            },
        )
        await dispatch_webhooks(
            event_name=analytics_events.ACTIVITY_COMPLETED,
            org_id=course.org_id,
            data={
                "user": {"user_uuid": user.user_uuid, "email": user.email, "username": user.username},
                "activity": {"activity_uuid": activity_uuid, "activity_type": activity.activity_type or ""},
                "course": {"course_uuid": course.course_uuid, "name": course.name},
            },
        )

    # Fire COURSE_COMPLETED when this specific activity completion pushed the
    # course over the finish line. Two conditions:
    #   1. This call actually added a new TrailStep (is_new_completion), so
    #      it represents a real transition, not a re-visit of an already-done
    #      activity.
    #   2. All activities in the course now have completed TrailSteps.
    #
    # We intentionally do NOT use ``check_course_completion_and_create_certificate``'s
    # return value here because it only reports True when a new certificate
    # row is created; courses without a configured certification would never
    # fire this webhook otherwise. See that function's docstring for context.
    course_was_completed = False
    if is_new_completion and course and course.id:
        course_was_completed = await is_course_fully_completed(user.id, course.id, db_session)

    # Always run the certificate side effect when the course is complete,
    # regardless of whether a cert is configured (the function no-ops if none).
    if course_was_completed and course and course.id:
        try:
            await check_course_completion_and_create_certificate(
                request, user.id, course.id, db_session
            )
        except Exception:
            # Certificate creation must not block the webhook dispatch.
            pass

        # Flip the enrollment row to COMPLETED so analytics/enrollment counts
        # match reality. Kept OUTSIDE the certificate try/except above so a
        # cert failure never leaves a completed course stuck "in progress".
        await sync_trailrun_status(user.id, course.id, db_session)

    if is_new_completion and course.id:
        notify_ee_learner_progress(user.id, course.id)

    if course_was_completed:
        await track(
            event_name=analytics_events.COURSE_COMPLETED,
            org_id=course.org_id,
            user_id=user.id,
            properties={"course_uuid": course.course_uuid},
        )
        await record_audit_event(
            event_type=UserAuditEventType.COURSE_COMPLETED,
            user_id=user.id,
            org_id=course.org_id,
            target_uuid=course.course_uuid,
            metadata={"course_name": course.name},
        )
        await dispatch_webhooks(
            event_name=analytics_events.COURSE_COMPLETED,
            org_id=course.org_id,
            data={
                "user": {"user_uuid": user.user_uuid, "email": user.email, "username": user.username},
                "course": {"course_uuid": course.course_uuid, "name": course.name},
            },
        )

    statement = select(TrailRun).where(TrailRun.trail_id == trail.id, TrailRun.user_id == user.id)
    trail_runs_raw = (await db_session.execute(statement)).scalars().all()

    return await _build_trail_read(trail, list(trail_runs_raw), db_session, user_id=user.id)


async def remove_activity_from_trail(
    request: Request,
    user: PublicUser | AnonymousUser,
    activity_uuid: str,
    db_session: AsyncSession,
) -> TrailRead:
    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )

    # Look for the activity
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Activity not found"
        )

    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course not found"
        )

    trail = await _find_trail(db_session, course.org_id, user.id)

    if not trail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Trail not found"
        )

    # Delete the trail step for this activity
    statement = select(TrailStep).where(
        TrailStep.activity_id == activity.id,
        TrailStep.user_id == user.id,
        TrailStep.trail_id == trail.id
    )
    trail_step = (await db_session.execute(statement)).scalars().first()

    if trail_step:
        await db_session.delete(trail_step)
        await db_session.commit()
        # Completion may have been lost, so demote the enrollment back to
        # in-progress so counts stay accurate.
        if course.id:
            await sync_trailrun_status(user.id, course.id, db_session)
            notify_ee_learner_progress(user.id, course.id)

    # Get updated trail data
    statement = select(TrailRun).where(TrailRun.trail_id == trail.id, TrailRun.user_id == user.id)
    trail_runs_raw = (await db_session.execute(statement)).scalars().all()

    return await _build_trail_read(trail, list(trail_runs_raw), db_session, user_id=user.id)


async def add_course_to_trail(
    request: Request,
    user: PublicUser | AnonymousUser,
    course_uuid: str,
    db_session: AsyncSession,
) -> TrailRead:
    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )

    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course not found"
        )

    await check_resource_access(
        request, db_session, user, course.course_uuid, AccessAction.READ
    )

    # check if run already exists
    statement = select(TrailRun).where(
        TrailRun.course_id == course.id, TrailRun.user_id == user.id
    )
    trailrun = (await db_session.execute(statement)).scalars().first()

    if trailrun:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="TrailRun already exists"
        )

    # A learner's first enrollment creates their trail, as completing an
    # activity or reading the trail already does. Only API clients hit this:
    # the web app reads the trail (creating it) before it enrolls.
    trail = await check_trail_presence(
        course.org_id, user.id, request, user, db_session
    )

    statement = select(TrailRun).where(
        TrailRun.trail_id == trail.id, TrailRun.course_id == course.id, TrailRun.user_id == user.id
    )
    trail_run = (await db_session.execute(statement)).scalars().first()

    if not trail_run:
        trail_run = TrailRun(
            trail_id=trail.id if trail.id is not None else 0,
            course_id=course.id if course.id is not None else 0,
            org_id=course.org_id,
            user_id=user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db_session.add(trail_run)
        await db_session.commit()
        await db_session.refresh(trail_run)

    # Track course enrollment
    await track(
        event_name=analytics_events.COURSE_ENROLLED,
        org_id=course.org_id,
        user_id=user.id,
        properties={"course_uuid": course.course_uuid},
    )
    await record_audit_event(
        event_type=UserAuditEventType.COURSE_ENROLLED,
        user_id=user.id,
        org_id=course.org_id,
        target_uuid=course.course_uuid,
        metadata={"course_name": course.name},
    )
    await dispatch_webhooks(
        event_name=analytics_events.COURSE_ENROLLED,
        org_id=course.org_id,
        data={
            "user": {"user_uuid": user.user_uuid, "email": user.email, "username": user.username},
            "course": {"course_uuid": course.course_uuid, "name": course.name},
        },
    )

    statement = select(TrailRun).where(TrailRun.trail_id == trail.id, TrailRun.user_id == user.id)
    trail_runs_raw = (await db_session.execute(statement)).scalars().all()

    return await _build_trail_read(trail, list(trail_runs_raw), db_session, user_id=user.id)


async def remove_course_from_trail(
    request: Request,
    user: PublicUser | AnonymousUser,
    course_uuid: str,
    db_session: AsyncSession,
) -> TrailRead:
    if isinstance(user, AnonymousUser):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Anonymous users cannot access this endpoint",
        )

    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Course not found"
        )

    trail = await _find_trail(db_session, course.org_id, user.id)

    if not trail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Trail not found"
        )

    statement = select(TrailRun).where(
        TrailRun.trail_id == trail.id, TrailRun.course_id == course.id, TrailRun.user_id == user.id
    )
    trail_run = (await db_session.execute(statement)).scalars().first()

    if trail_run:
        await db_session.delete(trail_run)

    # Delete all trail steps for this course in a single statement.
    # Both the TrailRun delete and the TrailStep delete are committed together
    # so a failure cannot leave orphaned (and still "complete") TrailSteps that
    # would resurrect the course's completion state if it is re-added later.
    await db_session.execute(
        sql_delete(TrailStep).where(
            TrailStep.course_id == course.id,
            TrailStep.user_id == user.id,
        )
    )
    await db_session.commit()
    notify_ee_learner_progress(user.id, course.id)

    # Only a real enrollment that was removed counts as leaving the course.
    if trail_run:
        await track(
            event_name=analytics_events.COURSE_LEFT,
            org_id=course.org_id,
            user_id=user.id,
            properties={"course_uuid": course.course_uuid},
        )

    statement = select(TrailRun).where(TrailRun.trail_id == trail.id, TrailRun.user_id == user.id)
    trail_runs_raw = (await db_session.execute(statement)).scalars().all()

    return await _build_trail_read(trail, list(trail_runs_raw), db_session, user_id=user.id)
