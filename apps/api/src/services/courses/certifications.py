import logging
import secrets
from typing import List, Optional
from uuid import uuid4
from datetime import datetime
from sqlmodel import select, func
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlalchemy import Select
from sqlalchemy.exc import IntegrityError
from fastapi import HTTPException, Request
from src.db.courses.certifications import (
    Certifications,
    CertificationCreate,
    CertificationRead,
    CertificationUpdate,
    CertificateUser,
    CertificateUserRead,
)
from src.db.courses.courses import Course
from src.db.courses.activities import Activity
from src.db.courses.chapter_activities import ChapterActivity
from src.db.trail_steps import TrailStep
from src.db.users import PublicUser, AnonymousUser, APITokenUser
from src.security.rbac import check_resource_access, AccessAction
from src.security.rbac.rbac import authorization_verify_api_token_permissions
from src.services.analytics.analytics import track
from src.services.analytics import events as analytics_events
from src.services.audit.audit import record_audit_event
from src.db.user_audit_events import UserAuditEventType
from src.services.webhooks.dispatch import dispatch_webhooks

logger = logging.getLogger(__name__)


####################################################
# CRUD
####################################################


async def _check_certification_access(
    request: Request,
    db_session: AsyncSession,
    current_user,
    course_uuid: str,
    action: AccessAction,
) -> None:
    """Course access for users; for API tokens, their ``certifications``
    rights bucket (capped by ``courses`` when the token was minted) within the
    course's org."""
    if isinstance(current_user, APITokenUser):
        await authorization_verify_api_token_permissions(
            request, current_user, action.value, course_uuid, db_session,
            resource_type_override="certifications",
        )
        return
    await check_resource_access(request, db_session, current_user, course_uuid, action)


async def _certificates_in_plan(certification: Certifications, db_session: AsyncSession) -> bool:
    """Whether the course's org may still issue certificates (a Pro feature
    on SaaS). Certificates already issued stay valid either way."""
    from src.security.features_utils.plan_check import check_org_plan

    course = await db_session.get(Course, certification.course_id)
    if course is None:
        return False
    try:
        await check_org_plan(course.org_id, "pro", "Certifications", db_session, feature="certifications")
    except HTTPException:
        return False
    return True


async def create_certification(
    request: Request,
    certification_object: CertificationCreate,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> CertificationRead:
    """Create a new certification for a course"""
    
    # Check if course exists
    statement = select(Course).where(Course.id == certification_object.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await _check_certification_access(request, db_session, current_user, course.course_uuid, AccessAction.CREATE)

    # Plan gate: the router wrapper can't see the org (it's in the body)
    from src.security.features_utils.plan_check import check_org_plan
    await check_org_plan(course.org_id, "pro", "Certifications", db_session, feature="certifications")

    # Create certification
    certification = Certifications(
        course_id=certification_object.course_id,
        config=certification_object.config or {},
        certification_uuid=str(f"certification_{uuid4()}"),
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    # Insert certification in DB
    db_session.add(certification)
    await db_session.commit()
    await db_session.refresh(certification)

    return CertificationRead(**certification.model_dump())


async def get_certification(
    request: Request,
    certification_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> CertificationRead:
    """Get a single certification by certification_id"""
    
    statement = select(Certifications).where(Certifications.certification_uuid == certification_uuid)
    certification = (await db_session.execute(statement)).scalars().first()

    if not certification:
        raise HTTPException(
            status_code=404,
            detail="Certification not found",
        )

    # Get course for RBAC check
    statement = select(Course).where(Course.id == certification.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await _check_certification_access(request, db_session, current_user, course.course_uuid, AccessAction.READ)

    return CertificationRead(**certification.model_dump())


async def get_certifications_by_course(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> List[CertificationRead]:
    """Get all certifications for a course"""
    
    # Get course for RBAC check
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await _check_certification_access(request, db_session, current_user, course_uuid, AccessAction.READ)

    # Get certifications for this course
    statement = select(Certifications).where(Certifications.course_id == course.id)
    certifications = (await db_session.execute(statement)).scalars().all()

    return [CertificationRead(**certification.model_dump()) for certification in certifications]


async def update_certification(
    request: Request,
    certification_uuid: str,
    certification_object: CertificationUpdate,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> CertificationRead:
    """Update a certification"""
    
    statement = select(Certifications).where(Certifications.certification_uuid == certification_uuid)
    certification = (await db_session.execute(statement)).scalars().first()

    if not certification:
        raise HTTPException(
            status_code=404,
            detail="Certification not found",
        )

    # Get course for RBAC check
    statement = select(Course).where(Course.id == certification.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await _check_certification_access(request, db_session, current_user, course.course_uuid, AccessAction.UPDATE)

    # Update only the fields that were passed in
    for var, value in vars(certification_object).items():
        if value is not None:
            setattr(certification, var, value)

    # Update the update_date
    certification.update_date = str(datetime.now())

    db_session.add(certification)
    await db_session.commit()
    await db_session.refresh(certification)

    return CertificationRead(**certification.model_dump())


async def delete_certification(
    request: Request,
    certification_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> dict:
    """Delete a certification"""
    
    statement = select(Certifications).where(Certifications.certification_uuid == certification_uuid)
    certification = (await db_session.execute(statement)).scalars().first()

    if not certification:
        raise HTTPException(
            status_code=404,
            detail="Certification not found",
        )

    # Get course for RBAC check
    statement = select(Course).where(Course.id == certification.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check
    await _check_certification_access(request, db_session, current_user, course.course_uuid, AccessAction.DELETE)

    # CertificateUser.certification_id is declared ON DELETE CASCADE, so deleting
    # the template also destroys every certificate ever awarded from it: the
    # learners' "my certificates" list empties and every verification link they
    # shared, including the QR code printed on already-downloaded PDFs, starts
    # reporting the certificate as revoked. That is irreversible: re-creating the
    # template mints a new id, and nothing re-issues to past graduates.
    #
    # Refuse instead. Awarded certificates must be revoked deliberately, one at a
    # time, through revoke_user_certificate, which also emits the revocation
    # analytics and webhooks that a silent cascade skips entirely.
    awarded_count = (await db_session.execute(
        select(func.count(CertificateUser.id)).where(
            CertificateUser.certification_id == certification.id
        )
    )).scalar_one()

    if awarded_count:
        raise HTTPException(
            status_code=409,
            detail=(
                f"This certification has {awarded_count} awarded "
                f"certificate{'s' if awarded_count != 1 else ''}. Deleting it would "
                "permanently destroy them and break the verification links their "
                "holders have shared. Disable the certification instead, or revoke "
                "the certificates individually first."
            ),
        )

    await db_session.delete(certification)
    await db_session.commit()

    return {"detail": "Certification deleted successfully"}


####################################################
# Certificate User Functions
####################################################


async def create_certificate_user(
    request: Request,
    user_id: int,
    certification_id: int,
    db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | None = None,
) -> CertificateUserRead:
    """
    Create a certificate user link
    
    SECURITY NOTES:
    - This function should only be called by authorized users (course owners, instructors, or system)
    - When called from check_course_completion_and_create_certificate, it's a system operation
    - When called directly, requires proper RBAC checks
    """
    
    # Check if certification exists
    statement = select(Certifications).where(Certifications.id == certification_id)
    certification = (await db_session.execute(statement)).scalars().first()

    if not certification:
        raise HTTPException(
            status_code=404,
            detail="Certification not found",
        )

    # SECURITY: If current_user is provided, perform RBAC check
    if current_user:
        # Get course for RBAC check
        statement = select(Course).where(Course.id == certification.course_id)
        course = (await db_session.execute(statement)).scalars().first()

        if not course:
            raise HTTPException(
                status_code=404,
                detail="Course not found",
            )

        # Require course ownership or instructor role for creating certificates
        await _check_certification_access(request, db_session, current_user, course.course_uuid, AccessAction.CREATE)

    # Check if certificate user already exists
    statement = select(CertificateUser).where(
        CertificateUser.user_id == user_id,
        CertificateUser.certification_id == certification_id
    )
    existing_certificate_user = (await db_session.execute(statement)).scalars().first()

    if existing_certificate_user:
        raise HTTPException(
            status_code=400,
            detail="User already has a certificate for this course",
        )

    # Generate readable certificate user UUID
    current_year = datetime.now().year
    current_month = datetime.now().month
    current_day = datetime.now().day
    
    # Get user to extract user_uuid
    from src.db.users import User
    statement = select(User).where(User.id == user_id)
    user = (await db_session.execute(statement)).scalars().first()
    
    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )
    
    # Extract last 4 characters from user_uuid for uniqueness (since all start with "user_")
    user_uuid_short = user.user_uuid[-4:] if user.user_uuid else "USER"
    
    _alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    random_prefix = secrets.choice(_alpha) + secrets.choice(_alpha)

    today_user_prefix = f"{random_prefix}-{current_year}{current_month:02d}{current_day:02d}-{user_uuid_short}-"

    next_number_str = secrets.token_hex(4)  # 8-char hex suffix, collision-safe

    user_certification_uuid = f"{today_user_prefix}{next_number_str}"

    # Create certificate user
    certificate_user = CertificateUser(
        user_id=user_id,
        certification_id=certification_id,
        user_certification_uuid=user_certification_uuid,
        created_at=str(datetime.now()),
        updated_at=str(datetime.now()),
    )

    db_session.add(certificate_user)
    try:
        await db_session.commit()
    except IntegrityError:
        # A concurrent completion check inserted the certificate first. The
        # unique (user_id, certification_id) constraint tripped, so treat it as
        # "already issued" and return the existing row instead of 500-ing.
        await db_session.rollback()
        existing = (
            await db_session.execute(
                select(CertificateUser).where(
                    CertificateUser.user_id == user_id,
                    CertificateUser.certification_id == certification_id,
                )
            )
        ).scalars().first()
        if existing:
            return CertificateUserRead(**existing.model_dump())
        raise
    await db_session.refresh(certificate_user)

    # Track certificate_claimed event for analytics and webhooks
    try:
        course = (await db_session.execute(
            select(Course).where(Course.id == certification.course_id)
        )).scalars().first()
        if course:
            await track(
                event_name=analytics_events.CERTIFICATE_CLAIMED,
                org_id=course.org_id,
                user_id=user_id,
                properties={
                    "course_uuid": course.course_uuid,
                },
            )
            await record_audit_event(
                event_type=UserAuditEventType.CERTIFICATE_CLAIMED,
                user_id=user_id,
                org_id=course.org_id,
                target_uuid=user_certification_uuid,
                metadata={
                    "course_uuid": course.course_uuid,
                    "course_name": course.name,
                },
            )
            await dispatch_webhooks(
                event_name=analytics_events.CERTIFICATE_CLAIMED,
                org_id=course.org_id,
                data={
                    "user": {
                        "user_uuid": user.user_uuid,
                        "email": user.email,
                        "username": user.username,
                    },
                    "course": {
                        "course_uuid": course.course_uuid,
                        "name": course.name,
                    },
                    "certificate": {
                        "user_certification_uuid": certificate_user.user_certification_uuid,
                    },
                },
            )
            from src.services.notifications.events import notify_certificate

            await notify_certificate(db_session, user_id, course, certificate_user.user_certification_uuid)
    except Exception as e:
        logger.warning("Certificate tracking failed (non-critical): %s", e)

    return CertificateUserRead(**certificate_user.model_dump())


async def revoke_user_certificate(
    user_id: int,
    course_id: int,
    db_session: AsyncSession,
    reason: str = "revoked",
) -> bool:
    """Revoke any certificate this user holds for the given course.

    Deletes the CertificateUser row and emits a ``certificate_revoked``
    analytics + webhook event so downstream systems learn the certificate is no
    longer valid (previously the row was silently deleted on retry/reject with
    no signal, and a re-pass fired a second ``certificate_claimed``). No-ops and
    returns False when the course has no certification or the user holds none.
    The event dispatch is best-effort and never fails the caller.
    """
    from src.db.users import User

    certification = (await db_session.execute(
        select(Certifications).where(Certifications.course_id == course_id)
    )).scalars().first()
    if not certification or not certification.id:
        return False

    cert_user = (await db_session.execute(
        select(CertificateUser).where(
            CertificateUser.user_id == user_id,
            CertificateUser.certification_id == certification.id,
        )
    )).scalars().first()
    if not cert_user:
        return False

    revoked_uuid = cert_user.user_certification_uuid
    await db_session.delete(cert_user)
    await db_session.commit()

    from src.core.ee_hooks import notify_ee_certificate_revoked

    notify_ee_certificate_revoked(revoked_uuid, reason)

    # Best-effort revocation event (mirrors the claimed-event payload shape).
    try:
        course = (await db_session.execute(
            select(Course).where(Course.id == course_id)
        )).scalars().first()
        user = (await db_session.execute(
            select(User).where(User.id == user_id)
        )).scalars().first()
        if course:
            await track(
                event_name=analytics_events.CERTIFICATE_REVOKED,
                org_id=course.org_id,
                user_id=user_id,
                properties={"course_uuid": course.course_uuid, "reason": reason},
            )
            await dispatch_webhooks(
                event_name=analytics_events.CERTIFICATE_REVOKED,
                org_id=course.org_id,
                data={
                    "user": {
                        "user_uuid": getattr(user, "user_uuid", None),
                        "email": getattr(user, "email", None),
                        "username": getattr(user, "username", None),
                    },
                    "course": {
                        "course_uuid": course.course_uuid,
                        "name": course.name,
                    },
                    "certificate": {"user_certification_uuid": revoked_uuid},
                    "reason": reason,
                },
            )
    except Exception as e:
        logger.warning("Certificate revocation tracking failed (non-critical): %s", e)

    return True


async def get_user_certificates_for_course(
    request: Request,
    course_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
) -> List[dict]:
    """Get all certificates for a user in a specific course with certification details"""
    
    # Check if course exists
    statement = select(Course).where(Course.course_uuid == course_uuid)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # RBAC check. A signed-in user always reads their OWN certificates, even
    # once the course is unpublished or out of reach: the query below only
    # returns the caller's own records (empty for anyone who earned none) and
    # no course content, so course access isn't what guards it.
    if isinstance(current_user, APITokenUser) or not current_user.id:
        await _check_certification_access(request, db_session, current_user, course_uuid, AccessAction.READ)

    # Get all certifications for this course
    statement = select(Certifications).where(Certifications.course_id == course.id)
    certifications = (await db_session.execute(statement)).scalars().all()

    if not certifications:
        return []

    # Get all certificate users for this user and these certifications
    certification_ids = [cert.id for cert in certifications if cert.id]
    if not certification_ids:
        return []

    # Batch fetch all certificate users for this user and these certifications
    statement = select(CertificateUser).where(
        CertificateUser.user_id == current_user.id,
        CertificateUser.certification_id.in_(certification_ids)  # type: ignore
    )
    cert_users = (await db_session.execute(statement)).scalars().all()

    if not cert_users:
        return []

    # Build a map of certification_id -> Certifications (already fetched above)
    cert_map = {cert.id: cert for cert in certifications if cert.id}

    # The recipient is always the requesting user (query filters on
    # current_user.id), so the name can be attached without an extra lookup.
    # Needed so the certificate page/PDF can show who it was awarded to.
    recipient = {
        "user_uuid": getattr(current_user, "user_uuid", None),
        "username": getattr(current_user, "username", None),
        "first_name": getattr(current_user, "first_name", None),
        "last_name": getattr(current_user, "last_name", None),
    }

    result = []
    for cert_user in cert_users:
        certification = cert_map.get(cert_user.certification_id)
        result.append({
            "certificate_user": CertificateUserRead(**cert_user.model_dump()),
            "certification": CertificationRead(**certification.model_dump()) if certification else None,
            "user": recipient,
        })

    return result


async def is_course_fully_completed(
    user_id: int,
    course_id: int,
    db_session: AsyncSession,
) -> bool:
    """
    Pure completion check: returns True iff every activity in the course has
    a completed TrailStep for the given user. No side effects, no certificate
    involvement.

    Uses COUNT aggregates instead of fetching all rows so this stays fast
    even on large courses.
    """
    # Only PUBLISHED activities count toward completion. A draft/unpublished
    # activity is never shown to the learner, so counting it in the total would
    # make the course impossible to complete (and permanently withhold the
    # certificate).
    total_activities = (await db_session.execute(
        select(func.count(ChapterActivity.id))
        .join(Activity, Activity.id == ChapterActivity.activity_id)
        .where(ChapterActivity.course_id == course_id, Activity.published == True)
    )).scalar_one()
    if not total_activities:
        return False

    completed_activities = (await db_session.execute(
        select(func.count(func.distinct(TrailStep.activity_id)))
        .join(
            ChapterActivity,
            (ChapterActivity.activity_id == TrailStep.activity_id)
            & (ChapterActivity.course_id == TrailStep.course_id),
        )
        .join(Activity, Activity.id == ChapterActivity.activity_id)
        .where(
            TrailStep.user_id == user_id,
            TrailStep.course_id == course_id,
            TrailStep.complete == True,
            Activity.published == True,
        )
    )).scalar_one()

    return completed_activities >= total_activities


async def sync_trailrun_status(
    user_id: int,
    course_id: int,
    db_session: AsyncSession,
    is_complete: bool | None = None,
) -> None:
    """
    Keep the enrollment row (TrailRun.status) in sync with actual course
    completion. This is the single field every enrollment/analytics "completed"
    vs "in progress" number is derived from, yet nothing used to flip it, so
    fully completed, certified learners still counted as in-progress.

    Derives the status from :func:`is_course_fully_completed` and promotes the
    run to STATUS_COMPLETED when done, or demotes it back to STATUS_IN_PROGRESS
    if completion was lost (e.g. an activity was un-completed). PAUSED and
    CANCELLED runs are left untouched; those are explicit learner/teacher
    states, not derived from progress. No-ops when nothing needs to change.
    """
    from src.db.trail_runs import TrailRun, StatusEnum

    trailrun = (await db_session.execute(
        select(TrailRun).where(
            TrailRun.course_id == course_id,
            TrailRun.user_id == user_id,
        )
    )).scalars().first()

    if not trailrun:
        return

    # Only completion-derived states are managed here.
    if trailrun.status not in (
        StatusEnum.STATUS_IN_PROGRESS,
        StatusEnum.STATUS_COMPLETED,
    ):
        return

    # Callers that already know whether the course is complete pass it in;
    # this same pair of aggregates otherwise runs several times per submit.
    if is_complete is None:
        is_complete = await is_course_fully_completed(user_id, course_id, db_session)
    target = (
        StatusEnum.STATUS_COMPLETED if is_complete else StatusEnum.STATUS_IN_PROGRESS
    )

    if trailrun.status != target:
        trailrun.status = target
        trailrun.update_date = str(datetime.now())
        db_session.add(trailrun)
        await db_session.commit()


async def are_course_assignments_passed(
    user_id: int,
    course_id: int,
    db_session: AsyncSession,
) -> bool:
    """
    Certificate eligibility gate: returns True iff EVERY published assignment
    activity in the course has been graded AND passed by the user.

    - A course with no assignments returns True (completion alone certifies).
    - A missing submission, a not-yet-GRADED submission (SUBMITTED/PENDING), or a
      graded-but-failed submission all return False, so the certificate is
      withheld until the learner actually passes.
    - A formative (``ungraded``) assignment is the exception: it is satisfied by
      being handed in, since it is never graded at all.
    - Pass/fail reuses the canonical grader with the assignment's configured
      threshold, so "certified" always agrees with the score shown to the learner.

    This is intentionally separate from course *completion* (progress/analytics):
    completion means "all activities done", certification means "all assessments
    passed".
    """
    asked = {(user_id, course_id)}
    return await passed_course_assignments([user_id], asked, db_session) == asked


async def passed_course_assignments(
    users: list[int] | Select,
    asked: set[tuple[int, int]],
    db_session: AsyncSession,
) -> set[tuple[int, int]]:
    """``are_course_assignments_passed`` for many learners: the (user id,
    course id) pairs of ``asked`` that pass, with three queries however many
    there are. ``users`` are the learners: their ids, or a query for them."""
    if not asked:
        return set()
    # Lazy imports: the assignments service imports this module at load time, so
    # importing it at module top would create a cycle.
    from src.db.courses.assignments import (
        Assignment,
        AssignmentTask,
        AssignmentUserSubmission,
        AssignmentUserSubmissionStatus,
    )
    from src.services.courses.activities.assignments import (
        _HANDED_IN_STATUSES,
        compute_assignment_grade,
    )

    # Assignments that belong to activities actually in their course. Use an
    # EXISTS subquery (not a join) so an activity reused across chapters isn't
    # double-counted. Same rule as is_course_fully_completed: only PUBLISHED
    # activities count. The activity's flag decides, not the assignment's own
    # copy of it, because that is the one that lets learners in.
    assignments = (await db_session.execute(
        select(Assignment).where(
            Assignment.course_id.in_({course_id for _, course_id in asked}),
            select(ChapterActivity.id)
            .join(Activity, Activity.id == ChapterActivity.activity_id)
            .where(
                ChapterActivity.course_id == Assignment.course_id,
                ChapterActivity.activity_id == Assignment.activity_id,
                Activity.published == True,
            ).exists(),
        )
    )).scalars().all()

    if not assignments:
        return set(asked)

    assignment_ids = [a.id for a in assignments if a.id is not None]

    # Max grade per assignment (sum of task max values), one grouped query.
    max_rows = (await db_session.execute(
        select(
            AssignmentTask.assignment_id,
            func.coalesce(func.sum(AssignmentTask.max_grade_value), 0),
        )
        .where(AssignmentTask.assignment_id.in_(assignment_ids))
        .group_by(AssignmentTask.assignment_id)
    )).all()
    max_by_assignment = {aid: int(m or 0) for aid, m in max_rows}

    # Each user's submission per assignment (at most one row each).
    submissions = {
        (user_id, assignment_id): (submission_status, grade)
        for user_id, assignment_id, submission_status, grade in (await db_session.execute(
            select(
                AssignmentUserSubmission.user_id,
                AssignmentUserSubmission.assignment_id,
                AssignmentUserSubmission.submission_status,
                AssignmentUserSubmission.grade,
            ).where(
                AssignmentUserSubmission.user_id.in_(users),
                AssignmentUserSubmission.assignment_id.in_(assignment_ids),
            )
        )).all()
    }

    def passes(user_id: int, assignment: Assignment) -> bool:
        submission_status, grade = submissions.get((user_id, assignment.id), (None, None))
        # A formative (ungraded) assignment has no grade to pass or fail; it is
        # satisfied by handing the work in. Requiring GRADED here would make an
        # ungraded assignment permanently block every certificate in its course,
        # since nothing ever moves that submission out of SUBMITTED.
        if getattr(assignment, "ungraded", False):
            return submission_status in _HANDED_IN_STATUSES
        # An assignment with no gradable points (no tasks / all-zero max) can't
        # be passed or failed. Treat it as vacuously passed so it doesn't
        # permanently block the certificate.
        max_grade = max_by_assignment.get(assignment.id, 0)
        if max_grade <= 0:
            return True
        if submission_status != AssignmentUserSubmissionStatus.GRADED:
            return False
        return compute_assignment_grade(
            int(grade or 0),
            max_grade,
            assignment.grading_type,
            pass_threshold_percentage=assignment.pass_threshold_percentage,
        )["passed"]

    by_course: dict[int, list[Assignment]] = {}
    for assignment in assignments:
        by_course.setdefault(assignment.course_id, []).append(assignment)
    return {
        (user_id, course_id)
        for user_id, course_id in asked
        if all(passes(user_id, assignment) for assignment in by_course.get(course_id, []))
    }


async def check_course_completion_and_create_certificate(
    request: Request,
    user_id: int,
    course_id: int,
    db_session: AsyncSession,
    is_complete: bool | None = None,
) -> bool:
    """
    Check if all activities in a course are completed and create certificate if so.

    NOTE: Returns True only when this call *creates a new certificate row*.
    That is False for courses without a certification even when the course is
    actually complete, so do NOT use this return value as the trigger for
    ``course_completed`` webhooks. Use :func:`is_course_fully_completed` for
    that, and call this function purely for the certificate side effect.

    ``is_complete`` lets a caller that has already run
    :func:`is_course_fully_completed` hand the answer over. The completion
    aggregates are identical, and the submit path used to run them three times
    for one submission: once here, once inside ``sync_trailrun_status``, and
    once more in the caller to gate the ``course_completed`` event.

    SECURITY NOTES:
    - This function is called by the system when activities are completed
    - It should only create certificates for users who have actually completed the course
    - The function is called from mark_activity_as_done_for_user which already has RBAC checks
    """
    # Keep the enrollment status (TrailRun.status) in sync on every completion
    # check. Assignment activities render their own submit flow instead of going
    # through add_activity_to_trail, so when the last activity in a course is an
    # assignment nothing else would flip the run to COMPLETED, leaving a
    # certified learner reported as "in progress" in analytics/enrollment. This
    # is idempotent (no-op when already correct) and also demotes if completion
    # was lost.
    # Same rule as is_course_fully_completed: only PUBLISHED activities count,
    # so a draft activity can't permanently block completion + certificate
    # issuance.
    if is_complete is None:
        is_complete = await is_course_fully_completed(user_id, course_id, db_session)

    await sync_trailrun_status(user_id, course_id, db_session, is_complete=is_complete)

    if is_complete:
        # A finished course can finish a learning path the learner follows.
        # Best-effort: it never fails the course completion itself.
        from src.services.paths.paths import check_paths_for_completed_course
        await check_paths_for_completed_course(request, user_id, course_id, db_session)

        # All activities completed, check if certification exists for this course
        statement = select(Certifications).where(Certifications.course_id == course_id)
        certification = (await db_session.execute(statement)).scalars().first()
        
        if certification and certification.id and await _certificates_in_plan(certification, db_session):
            # Certificate integrity: completion is necessary but not sufficient;
            # every graded assignment in the course must be passed. This withholds
            # the certificate from learners who finished all activities but failed
            # (or haven't yet been graded on) a required assessment.
            if not await are_course_assignments_passed(user_id, course_id, db_session):
                return False
            # SECURITY: Create certificate user link (system operation, no RBAC needed here)
            # This is called from mark_activity_as_done_for_user which already has proper RBAC checks
            try:
                await create_certificate_user(request, user_id, certification.id, db_session)
                return True  # Newly completed
            except HTTPException as e:
                if e.status_code == 400 and "already has a certificate" in e.detail:
                    # Certificate already exists; the course was completed before
                    return False
                else:
                    raise e
        
    return False


async def get_certificate_by_user_certification_uuid(
    request: Request,
    user_certification_uuid: str,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    lang: Optional[str] = None,
) -> dict:
    """Get a certificate by user_certification_uuid with certification details"""
    
    # Get certificate user by user_certification_uuid
    statement = select(CertificateUser).where(
        CertificateUser.user_certification_uuid == user_certification_uuid
    )
    certificate_user = (await db_session.execute(statement)).scalars().first()

    if not certificate_user:
        raise HTTPException(
            status_code=404,
            detail="Certificate not found",
        )

    # Get the associated certification
    statement = select(Certifications).where(Certifications.id == certificate_user.certification_id)
    certification = (await db_session.execute(statement)).scalars().first()

    if not certification:
        raise HTTPException(
            status_code=404,
            detail="Certification not found",
        )

    # Get course information
    statement = select(Course).where(Course.id == certification.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(
            status_code=404,
            detail="Course not found",
        )

    # No RBAC check - allow anyone to access certificates by UUID

    # The holder's name, which the certificate itself prints: a verification
    # page has to say who the credential belongs to. Nothing else about them.
    from src.db.users import User
    holder = (await db_session.execute(
        select(User).where(User.id == certificate_user.user_id)
    )).scalars().first()

    return {
        "certificate_user": CertificateUserRead(**certificate_user.model_dump()),
        "certification": CertificationRead(**certification.model_dump()),
        "course": await _course_card(db_session, course, lang),
        "user": {
            "user_uuid": getattr(holder, "user_uuid", None),
            "username": getattr(holder, "username", None),
            "first_name": getattr(holder, "first_name", None),
            "last_name": getattr(holder, "last_name", None),
        },
    }


async def _course_card(db_session: AsyncSession, course: Course, lang: Optional[str]) -> dict:
    """The course on a certificate; its name and description in the
    learner's language when that language version is published."""
    card = {
        "id": course.id,
        "course_uuid": course.course_uuid,
        "name": course.name,
        "description": course.description,
        "thumbnail_image": course.thumbnail_image,
        "org_id": course.org_id,
    }
    if lang:
        from src.services.courses.translations.learner import localize_course_list

        localized = {**card, "default_locale": course.default_locale}
        await localize_course_list(db_session, [localized], lang)
        card["name"] = localized.get("name") or course.name
        card["description"] = localized.get("description")
        card["locale"] = localized.get("locale")
    return card


async def get_all_user_certificates(
    request: Request,
    current_user: PublicUser | AnonymousUser,
    db_session: AsyncSession,
    lang: Optional[str] = None,
    org_id: int | None = None,
) -> List[dict]:
    """Get all certificates for the current user with complete linked information.

    With ``org_id``, only certificates whose course belongs to that org are
    returned; without it, every org's certificates are listed.
    """

    # Get all certificate users for this user
    # A session held to one org (LMS launch, custom domain) lists that org's certificates only.
    from src.security.session_context import held_org_id

    held = held_org_id()
    statement = select(CertificateUser).where(CertificateUser.user_id == current_user.id)
    certificate_users = (await db_session.execute(statement)).scalars().all()

    if not certificate_users:
        return []

    # Batch fetch all certifications
    cert_ids = list({cu.certification_id for cu in certificate_users})
    statement = select(Certifications).where(Certifications.id.in_(cert_ids))  # type: ignore
    certifications = (await db_session.execute(statement)).scalars().all()
    cert_map = {cert.id: cert for cert in certifications}

    # Batch fetch all courses
    course_ids = list({cert.course_id for cert in certifications if cert.course_id})
    if course_ids:
        statement = select(Course).where(Course.id.in_(course_ids))  # type: ignore
        courses = (await db_session.execute(statement)).scalars().all()
        course_map = {course.id: course for course in courses}
    else:
        course_map = {}

    # Batch fetch user information (all cert_users belong to current_user, but keep generic)
    from src.db.users import User
    user_ids = list({cu.user_id for cu in certificate_users})
    statement = select(User).where(User.id.in_(user_ids))  # type: ignore
    users = (await db_session.execute(statement)).scalars().all()
    user_map = {user.id: user for user in users}

    result = []
    for cert_user in certificate_users:
        certification = cert_map.get(cert_user.certification_id)
        if not certification:
            continue

        course = course_map.get(certification.course_id)
        if not course or (held is not None and course.org_id != held):
            continue
        if org_id is not None and course.org_id != org_id:
            continue

        user = user_map.get(cert_user.user_id)

        result.append({
            "certificate_user": CertificateUserRead(**cert_user.model_dump()),
            "certification": CertificationRead(**certification.model_dump()),
            "course": await _course_card(db_session, course, lang),
            "user": {
                "id": user.id if user else None,
                "user_uuid": user.user_uuid if user else None,
                "username": user.username if user else None,
                "email": user.email if user else None,
                "first_name": user.first_name if user else None,
                "last_name": user.last_name if user else None,
            } if user else None
        })

    return result