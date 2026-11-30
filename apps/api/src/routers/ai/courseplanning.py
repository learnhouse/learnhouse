import json
import logging
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlmodel import select

from src.db.organizations import Organization
from src.db.courses.courses import Course
from src.db.courses.chapters import Chapter
from src.db.courses.activities import Activity, ActivityTypeEnum, ActivitySubTypeEnum
from src.db.courses.course_chapters import CourseChapter
from src.db.courses.chapter_activities import ChapterActivity
from src.db.resource_authors import ResourceAuthor, ResourceAuthorshipEnum, ResourceAuthorshipStatusEnum
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.events.database import get_db_session
from src.db.users import PublicUser, AnonymousUser, APITokenUser
from src.security.auth import get_current_user, resolve_acting_user_id
from src.security.org_auth import is_org_member, enforce_org_mfa, require_org_create_permission
from src.security.rbac import check_resource_access, AccessAction
from src.security.features_utils.usage import (
    check_limits_with_usage,
    increase_feature_usage,
)
from src.services.ai import metering
from src.services.courses.activities.collab_notify import notify_collab_content_changed
from src.services.analytics import events as analytics_events
from src.services.analytics.analytics import track
from src.services.ai.llm import resolve_model_for_org, model_for_tier
from src.services.ai.llm.errors import ai_error_message, log_ai_failure
from src.services.ai.courseplanning import (
    get_course_planning_session,
    create_course_planning_session,
    save_course_planning_session,
    generate_course_plan_stream,
    generate_activity_content_stream,
    MAX_PLANNING_ITERATIONS,
    MAX_ACTIVITY_ITERATIONS,
    ENABLE_ACTIVITY_CONTENT_GENERATION,
)
from src.services.ai.schemas.courseplanning import (
    CoursePlanningSessionData,
    StartCoursePlanningSession,
    SendCoursePlanningMessage,
    FinalizeCoursePlanRequest,
    GenerateActivityContentRequest,
    SaveActivityContentRequest,
    CoursePlanningSessionResponse,
    FinalizeCoursePlanResponse,
    CoursePlanningMessage,
)

logger = logging.getLogger(__name__)

router = APIRouter()


async def _metered_sse(generator, session_uuid: str, meter, *, error_text: str, log_label: str, log_arg: str):
    """Stream ``generator`` as SSE with its model calls metered on ``meter``:
    settled before ``done`` (which carries ``credits``), refunded when the
    stream fails or produces nothing."""
    produced = False
    failed = False
    with metering.use_meter(meter):
        try:
            async for chunk in generator:
                produced = produced or bool(chunk)
                yield f"data: {json.dumps({'type': 'chunk', 'content': chunk})}\n\n"
            done: dict = {"type": "done", "session_uuid": session_uuid}
            if meter is not None:
                done["credits"] = await meter.settle(failed=not produced)
            yield f"data: {json.dumps(done)}\n\n"
        except Exception as e:
            failed = True
            log_ai_failure(logger, e, log_label, log_arg)
            message = ai_error_message(e, error_text)
            yield f"data: {json.dumps({'type': 'error', 'message': message})}\n\n"
        finally:
            if meter is not None and not meter.settled:
                try:
                    await meter.settle(failed=failed or not produced)
                except Exception:
                    logger.debug("Course planning credit settlement failed", exc_info=True)


async def event_generator(generator, session_uuid: str, meter=None):
    """Convert async generator to SSE format"""
    async for frame in _metered_sse(
        generator, session_uuid, meter,
        error_text="An internal error occurred while generating the stream.",
        log_label="Error in event_generator for session %s", log_arg=session_uuid,
    ):
        yield frame


async def event_generator_with_save(generator, session_uuid: str, activity_uuid: str, meter=None):
    """Convert async generator to SSE format.
    Note: Content saving is handled by the dedicated /save-activity-content endpoint
    called from the frontend after parsing the stream."""
    async for frame in _metered_sse(
        generator, session_uuid, meter,
        error_text="An internal error occurred while generating activity content.",
        log_label="Error in event_generator_with_save for activity %s", log_arg=activity_uuid,
    ):
        yield frame


async def _start_planning_charge(org_id: int, ai_model: str, db_session: AsyncSession, current_user):
    """Reserve a planning request (pro-tier models count as 3 units)."""
    units = 3 if ai_model == model_for_tier("pro") else 1
    return await metering.start(
        "course_planning", org_id=org_id, db=db_session,
        user_id=resolve_acting_user_id(current_user), units=units,
    )


def _load_owned_session(session_uuid: str, current_user) -> CoursePlanningSessionData:
    """The caller's planning session, or 404 (unknown, or started by someone else)."""
    session = get_course_planning_session(session_uuid)
    if not session or (
        session.user_id is not None and session.user_id != resolve_acting_user_id(current_user)
    ):
        raise HTTPException(status_code=404, detail="Session not found")
    return session


async def get_org_ai_model(org_id: int, db_session: AsyncSession) -> str:
    """Resolve the course-planning model for the org's plan (provider-agnostic)."""
    return await resolve_model_for_org(org_id, db_session, purpose="planning")


async def verify_user_org_membership(user_id: int, org_id: int, db_session: AsyncSession) -> bool:
    """Verify that the user is a member of the organization (backoffice staff bypass)."""
    member = await is_org_member(user_id, org_id, db_session)
    if member:
        await enforce_org_mfa(user_id, org_id, db_session)
    return member


async def require_activity_write_access(
    request: Request,
    activity: Activity,
    current_user: PublicUser | AnonymousUser | APITokenUser,
    db_session: AsyncSession,
) -> Course:
    """Require write rights on the course that owns ``activity``.

    Org membership only says "you belong to this tenant"; every other path that
    writes activity content also demands authorship or admin/maintainer on the
    owning course. These endpoints must not be a way around that.
    """
    statement = select(Course).where(Course.id == activity.course_id)
    course = (await db_session.execute(statement)).scalars().first()

    if not course:
        raise HTTPException(status_code=404, detail="Course not found")

    await check_resource_access(
        request, db_session, current_user, course.course_uuid, AccessAction.UPDATE
    )
    return course


@router.post(
    "/courseplanning/start",
    summary="Start course planning session (streaming)",
    description="Start a new AI course planning session for an organization and stream the generated course plan as Server-Sent Events (SSE). Consumes AI credits based on the organization's plan tier.",
    responses={
        200: {
            "description": "SSE stream of course planning events (chunk, done, error).",
            "content": {"text/event-stream": {}},
        },
        401: {"description": "Authentication required"},
        403: {"description": "User is not a member of this organization or insufficient credits"},
        404: {"description": "Organization not found"},
    },
)
async def start_course_planning_session(
    request: Request,
    session_request: StartCoursePlanningSession,
    current_user: PublicUser | AnonymousUser | APITokenUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    """
    Start a new course planning AI session with streaming response.
    Returns Server-Sent Events (SSE) stream.
    """
    # Validate organization exists
    statement = select(Organization).where(Organization.id == session_request.org_id)
    org = (await db_session.execute(statement)).scalars().first()

    if not org or org.id is None:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Verify user is a member of the organization
    if not await verify_user_org_membership(resolve_acting_user_id(current_user), org.id, db_session):
        raise HTTPException(status_code=403, detail="User is not a member of this organization")
    # Planning spends credits towards a course the caller will create: the
    # same create right finalize requires, so a learner can't drain the quota.
    await require_org_create_permission(current_user, org.id, db_session, "courses")

    # Get AI model; pro models cost more credits
    ai_model = await get_org_ai_model(org.id, db_session)
    # F-9: per-user + per-org rate limit before any compute / credit spend.
    from src.services.security.rate_limiting import enforce_ai_rate_limit
    enforce_ai_rate_limit(resolve_acting_user_id(current_user), org.id)
    # Atomic check+reserve via Redis Lua so concurrent streams can't race past
    # the plan limit. Raises 403 if quota would be exceeded.
    meter = await _start_planning_charge(org.id, ai_model, db_session, current_user)
    try:
        # Create new session with language
        session = create_course_planning_session(
            org_id=org.id, language=session_request.language,
            user_id=resolve_acting_user_id(current_user),
        )

        # Generate with streaming (include attachments if provided)
        stream = generate_course_plan_stream(
            prompt=session_request.prompt,
            session=session,
            model_name=ai_model,
            attachments=session_request.attachments
        )
    except BaseException:
        await meter.settle(failed=True)
        raise

    body = event_generator(stream, session.session_uuid, meter=meter)
    # The stream outlives this request's DB session: release it now so a
    # long LLM stream does not hold a pool connection. The generator never
    # touches it (metering settles on its own short session).
    await db_session.close()
    return StreamingResponse(
        body,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@router.post(
    "/courseplanning/iterate",
    summary="Iterate course planning session (streaming)",
    description="Continue an existing course planning session with a new user message and stream the updated plan as Server-Sent Events (SSE). Bounded by the session's max planning iterations.",
    responses={
        200: {
            "description": "SSE stream of course planning events (chunk, done, error).",
            "content": {"text/event-stream": {}},
        },
        400: {"description": "Maximum planning iterations reached"},
        401: {"description": "Authentication required"},
        403: {"description": "User is not a member of this organization or insufficient credits"},
        404: {"description": "Session or organization not found"},
    },
)
async def iterate_course_planning_session(
    request: Request,
    message_request: SendCoursePlanningMessage,
    current_user: PublicUser | AnonymousUser | APITokenUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    """
    Continue an existing course planning session with a new message.
    Returns Server-Sent Events (SSE) stream.
    """
    # Get existing session
    session = _load_owned_session(message_request.session_uuid, current_user)

    # Check iteration limit
    if session.planning_iteration_count >= session.max_planning_iterations:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum planning iterations ({MAX_PLANNING_ITERATIONS}) reached"
        )

    # Get the organization
    statement = select(Organization).where(Organization.id == session.org_id)
    org = (await db_session.execute(statement)).scalars().first()

    if not org or org.id is None:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Verify user is a member of the organization
    if not await verify_user_org_membership(resolve_acting_user_id(current_user), org.id, db_session):
        raise HTTPException(status_code=403, detail="User is not a member of this organization")
    # Planning spends credits towards a course the caller will create: the
    # same create right finalize requires, so a learner can't drain the quota.
    await require_org_create_permission(current_user, org.id, db_session, "courses")

    # Get AI model; pro models cost more credits
    ai_model = await get_org_ai_model(org.id, db_session)
    # F-9: per-user + per-org rate limit before any compute / credit spend.
    from src.services.security.rate_limiting import enforce_ai_rate_limit
    enforce_ai_rate_limit(resolve_acting_user_id(current_user), org.id)
    # Atomic check+reserve via Redis Lua so concurrent streams can't race past
    # the plan limit. Raises 403 if quota would be exceeded.
    meter = await _start_planning_charge(org.id, ai_model, db_session, current_user)
    try:
        # Use provided plan or session's current plan
        current_plan = message_request.current_plan or session.current_plan

        # Generate with streaming (include attachments if provided)
        stream = generate_course_plan_stream(
            prompt=message_request.message,
            session=session,
            model_name=ai_model,
            current_plan=current_plan,
            attachments=message_request.attachments
        )
    except BaseException:
        await meter.settle(failed=True)
        raise

    body = event_generator(stream, session.session_uuid, meter=meter)
    # The stream outlives this request's DB session: release it now so a
    # long LLM stream does not hold a pool connection. The generator never
    # touches it (metering settles on its own short session).
    await db_session.close()
    return StreamingResponse(
        body,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


@router.post(
    "/courseplanning/finalize",
    response_model=FinalizeCoursePlanResponse,
    summary="Finalize course plan",
    description="Finalize an AI-generated course plan and persist the course, chapters, and activities in the database. The calling user becomes the creator of the resulting course.",
    responses={
        200: {"description": "Course, chapters, and activities created from the plan.", "model": FinalizeCoursePlanResponse},
        400: {"description": "Course already created from this session"},
        401: {"description": "Authentication required"},
        403: {"description": "User is not a member of this organization, cannot create courses, or the course limit is reached"},
        404: {"description": "Session or organization not found"},
    },
)
async def finalize_course_plan(
    request: Request,
    finalize_request: FinalizeCoursePlanRequest,
    current_user: PublicUser | AnonymousUser | APITokenUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> FinalizeCoursePlanResponse:
    """
    Finalize the course plan and create the course structure in the database.
    Creates course, chapters, and activities.
    """
    # Get existing session
    session = _load_owned_session(finalize_request.session_uuid, current_user)

    # Check if already finalized
    if session.course_id is not None:
        raise HTTPException(status_code=400, detail="Course already created from this session")

    # Get the organization
    statement = select(Organization).where(Organization.id == session.org_id)
    org = (await db_session.execute(statement)).scalars().first()

    if not org or org.id is None:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Verify user is a member of the organization
    if not await verify_user_org_membership(resolve_acting_user_id(current_user), org.id, db_session):
        raise HTTPException(status_code=403, detail="User is not a member of this organization")

    # Membership is not permission to create. Finalizing writes a real Course
    # and makes the caller its CREATOR (which by itself grants update/delete
    # rights), so require the same courses.action_create right every other
    # course-creation path enforces.
    #
    await check_resource_access(request, db_session, current_user, "course_x", AccessAction.CREATE)
    await require_org_create_permission(current_user, org.id, db_session, "courses")
    # Same plan limit as create_course.
    await check_limits_with_usage("courses", org.id, db_session)

    plan = finalize_request.plan

    # Create the course
    course = Course(
        course_uuid=f"course_{uuid4()}",
        name=plan.name,
        description=plan.description,
        about=plan.description,
        learnings=plan.learnings,
        tags="|".join(plan.tags),
        public=False,  # Start as unpublished
        published=False,
        open_to_contributors=False,
        org_id=org.id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )

    db_session.add(course)
    await db_session.commit()
    await db_session.refresh(course)
    await increase_feature_usage("courses", org.id, db_session)
    await track(
        event_name=analytics_events.COURSE_CREATED,
        org_id=org.id,
        user_id=resolve_acting_user_id(current_user),
        properties={"course_uuid": course.course_uuid, "source": "ai"},
    )

    # Make the current user the creator of the course (resolve API tokens to
    # their creator so authorship records a real user_id, not the token id 0).
    resource_author = ResourceAuthor(
        resource_uuid=course.course_uuid,
        user_id=resolve_acting_user_id(current_user),
        authorship=ResourceAuthorshipEnum.CREATOR,
        authorship_status=ResourceAuthorshipStatusEnum.ACTIVE,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db_session.add(resource_author)
    await db_session.commit()

    # Create chapters and activities. Rows are flushed in three batches (to
    # get their ids) and committed once: a commit and a refresh per row made
    # a 5x4 plan about 75 database round trips, and a failure half way left a
    # half-built course behind.
    now = str(datetime.now())
    chapters = [
        Chapter(
            chapter_uuid=f"chapter_{uuid4()}",
            name=chapter_plan.name,
            description=chapter_plan.description,
            course_id=course.id,
            org_id=org.id,
            creation_date=now,
            update_date=now,
        )
        for chapter_plan in plan.chapters
    ]
    db_session.add_all(chapters)
    await db_session.flush()

    activities: list[list[Activity]] = []
    for chapter_index, (chapter, chapter_plan) in enumerate(zip(chapters, plan.chapters)):
        db_session.add(CourseChapter(
            course_id=course.id,
            chapter_id=chapter.id,
            org_id=org.id,
            creation_date=now,
            update_date=now,
            order=chapter_index,
        ))
        chapter_activities = [
            Activity(
                activity_uuid=f"activity_{uuid4()}",
                name=activity_plan.name,
                activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
                activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE,
                content={},  # Empty dict, content will be generated later
                details={"description": activity_plan.description},
                published=False,
                course_id=course.id,
                org_id=org.id,
                creation_date=now,
                update_date=now,
            )
            for activity_plan in chapter_plan.activities
        ]
        db_session.add_all(chapter_activities)
        activities.append(chapter_activities)
    await db_session.flush()

    created_chapters = []
    for chapter, chapter_plan, chapter_activities in zip(chapters, plan.chapters, activities):
        created_activities = []
        for activity_index, (activity, activity_plan) in enumerate(zip(chapter_activities, chapter_plan.activities)):
            db_session.add(ChapterActivity(
                chapter_id=chapter.id,
                activity_id=activity.id,
                course_id=course.id,
                org_id=org.id,
                creation_date=now,
                update_date=now,
                order=activity_index,
            ))
            created_activities.append({
                "activity_uuid": activity.activity_uuid,
                "activity_id": activity.id,
                "name": activity.name,
                "description": activity_plan.description,
                "suggested_blocks": activity_plan.suggested_blocks,
            })
        created_chapters.append({
            "chapter_uuid": chapter.chapter_uuid,
            "chapter_id": chapter.id,
            "name": chapter.name,
            "activities": created_activities,
        })
    await db_session.commit()

    # Update session with course_id
    session.course_id = course.id
    save_course_planning_session(session)

    return FinalizeCoursePlanResponse(
        course_uuid=course.course_uuid,
        course_id=course.id,  # type: ignore
        chapters=created_chapters,
    )


@router.post(
    "/courseplanning/generate-activity",
    summary="Generate activity content (streaming)",
    description="Generate AI content for a specific activity within a course planning session and stream it as Server-Sent Events (SSE). Bounded by the session's max activity iterations. Content must subsequently be persisted via the save-activity-content endpoint.",
    responses={
        200: {
            "description": "SSE stream of activity content generation events (chunk, done, error).",
            "content": {"text/event-stream": {}},
        },
        400: {"description": "Maximum activity iterations reached"},
        401: {"description": "Authentication required"},
        403: {"description": "Activity content generation disabled, user not a member of the organization, unable to edit the activity's course, or insufficient credits"},
        404: {"description": "Session, activity, course, or organization not found"},
    },
)
async def generate_activity_content(
    request: Request,
    content_request: GenerateActivityContentRequest,
    current_user: PublicUser | AnonymousUser | APITokenUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    """
    Generate content for a specific activity with streaming response.
    Returns Server-Sent Events (SSE) stream.
    """
    # Check if feature is enabled
    if not ENABLE_ACTIVITY_CONTENT_GENERATION:
        raise HTTPException(
            status_code=403,
            detail="Activity content generation is currently disabled"
        )

    # Get existing session
    session = _load_owned_session(content_request.session_uuid, current_user)

    # Check activity iteration limit
    activity_uuid = content_request.activity_uuid
    iteration_count = session.activity_iteration_counts.get(activity_uuid, 0)

    if iteration_count >= session.max_activity_iterations:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum activity iterations ({MAX_ACTIVITY_ITERATIONS}) reached"
        )

    # Validate activity exists
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found")

    # The activity is looked up globally, so authorization must follow the
    # activity's org, not the org the caller chose when creating the planning
    # session. A planning session never legitimately reaches across tenants,
    # and on an iteration the existing content is fed back into the prompt and
    # streamed to the caller, so this is a read of the victim's material.
    if activity.org_id != session.org_id:
        raise HTTPException(status_code=404, detail="Activity not found")

    # Get the organization that actually owns the activity
    statement = select(Organization).where(Organization.id == activity.org_id)
    org = (await db_session.execute(statement)).scalars().first()

    if not org or org.id is None:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Verify user is a member of the organization
    if not await verify_user_org_membership(resolve_acting_user_id(current_user), org.id, db_session):
        raise HTTPException(status_code=403, detail="User is not a member of this organization")

    # ...and that they may actually write this activity's course.
    await require_activity_write_access(request, activity, current_user, db_session)

    # Get AI model; pro models cost more credits
    ai_model = await get_org_ai_model(org.id, db_session)
    # F-9: per-user + per-org rate limit before any compute / credit spend.
    from src.services.security.rate_limiting import enforce_ai_rate_limit
    enforce_ai_rate_limit(resolve_acting_user_id(current_user), org.id)
    # Atomic check+reserve via Redis Lua so concurrent streams can't race past
    # the plan limit. Raises 403 if quota would be exceeded.
    meter = await _start_planning_charge(org.id, ai_model, db_session, current_user)
    try:
        # Get current content if iterating
        current_content = None
        if activity.content and iteration_count > 0:
            current_content = json.dumps(activity.content)

        # Generate with streaming
        stream = generate_activity_content_stream(
            session=session,
            activity_uuid=activity_uuid,
            activity_name=content_request.activity_name,
            activity_description=content_request.activity_description,
            chapter_name=content_request.chapter_name,
            course_name=content_request.course_name,
            course_description=content_request.course_description,
            model_name=ai_model,
            prompt=content_request.prompt,
            current_content=current_content
        )
    except BaseException:
        await meter.settle(failed=True)
        raise

    # Use event_generator_with_save to automatically save content to database when streaming completes
    body = event_generator_with_save(stream, session.session_uuid, activity_uuid, meter=meter)
    # The stream outlives this request's DB session: release it now so a
    # long LLM stream does not hold a pool connection. The generator never
    # touches it (metering settles on its own short session).
    await db_session.close()
    return StreamingResponse(
        body,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )


def validate_prosemirror_content(content: dict) -> tuple[bool, str]:
    """Validate that content is a valid ProseMirror document structure."""
    if not isinstance(content, dict):
        return False, "Content must be a JSON object"

    if content.get("type") != "doc":
        return False, "Content must have 'type': 'doc' at root level"

    if "content" not in content:
        return False, "Content must have a 'content' array"

    if not isinstance(content["content"], list):
        return False, "Content 'content' field must be an array"

    # Valid ProseMirror block types used in the editor
    valid_block_types = {
        "paragraph", "heading", "bulletList", "orderedList", "listItem",
        "codeBlock", "blockQuiz", "flipcard", "calloutInfo", "calloutWarning",
        "blockEmbed", "blockImage", "blockVideo", "blockPDF", "blockMathEquation",
        "table", "tableRow", "tableCell", "tableHeader", "horizontalRule",
        "hardBreak", "text", "scenarios", "blockUser", "blockWebPreview", "button", "badge",
        "blockLibrary", "flipcardGrid",
        "expSort", "expSequence", "expMatch", "expHotspot", "expGaps", "expMythFact",
        "expSpeedRound", "expEstimate", "expSpotMistake", "expCodeLock",
        "expVenn", "expLabel", "expWordGuess", "expConfidence", "expMatrix", "expReflect",
    }

    def check_node(node: dict, path: str = "root") -> tuple[bool, str]:
        if not isinstance(node, dict):
            return False, f"Node at {path} must be an object"

        node_type = node.get("type")
        if not node_type:
            return False, f"Node at {path} must have a 'type' field"

        if node_type not in valid_block_types and node_type != "doc":
            # Allow unknown types but log warning - editor may have new block types
            import logging
            logging.getLogger(__name__).warning(f"Unknown block type '{node_type}' at {path}")

        # Recursively check children
        if "content" in node and isinstance(node["content"], list):
            for i, child in enumerate(node["content"]):
                valid, msg = check_node(child, f"{path}.content[{i}]")
                if not valid:
                    return False, msg

        return True, ""

    # Validate each block in content array
    for i, block in enumerate(content["content"]):
        valid, msg = check_node(block, f"content[{i}]")
        if not valid:
            return False, msg

    return True, ""


@router.post(
    "/courseplanning/save-activity-content",
    summary="Save AI-generated activity content",
    description="Persist AI-generated ProseMirror content to an activity. The content is validated for correct document structure before being saved.",
    responses={
        200: {"description": "Activity content saved successfully."},
        400: {"description": "Invalid content structure"},
        401: {"description": "Authentication required"},
        403: {"description": "User is not a member of this organization or cannot edit this activity's course"},
        404: {"description": "Activity, course or organization not found"},
        500: {"description": "Failed to save content due to an internal error"},
    },
)
async def save_activity_content(
    request: Request,
    save_request: SaveActivityContentRequest,
    current_user: PublicUser | AnonymousUser | APITokenUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
):
    """
    Save AI-generated content to an activity.
    Validates content structure before saving.
    """
    import logging
    logger = logging.getLogger(__name__)

    activity_uuid = save_request.activity_uuid
    content = save_request.content

    logger.info("[Save Activity Content] === START ===")
    logger.info(f"[Save Activity Content] Activity UUID: {activity_uuid}")
    logger.info(f"[Save Activity Content] Content type: {type(content)}")
    # Content MUST be a ProseMirror document object. A non-dict payload (list,
    # string, etc.) previously skipped validation entirely and got written
    # straight into activity.content, corrupting the activity so the editor
    # fails to render it. Reject it up front.
    if not isinstance(content, dict):
        logger.error(f"[Save Activity Content] Content is not an object: {type(content)}")
        raise HTTPException(status_code=400, detail="Invalid content structure: Content must be a JSON object")

    logger.info(f"[Save Activity Content] Content keys: {list(content.keys())}")
    content_str = json.dumps(content)
    logger.info(f"[Save Activity Content] Content size: {len(content_str)} bytes")
    logger.info(f"[Save Activity Content] Content preview: {content_str[:500]}")

    # Validate ProseMirror structure
    is_valid, validation_error = validate_prosemirror_content(content)
    if not is_valid:
        logger.error(f"[Save Activity Content] Validation failed: {validation_error}")
        raise HTTPException(status_code=400, detail=f"Invalid content structure: {validation_error}")

    # Validate activity exists first
    statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
    activity = (await db_session.execute(statement)).scalars().first()

    if not activity:
        logger.error(f"[Save Activity Content] Activity not found: {activity_uuid}")
        raise HTTPException(status_code=404, detail="Activity not found")

    logger.info(f"[Save Activity Content] Found activity ID: {activity.id}, name: {activity.name}")
    logger.info(f"[Save Activity Content] Current content size: {len(json.dumps(activity.content)) if activity.content else 0} bytes")

    # Get organization for permission check
    statement = select(Organization).where(Organization.id == activity.org_id)
    org = (await db_session.execute(statement)).scalars().first()

    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Verify user is a member of the organization
    if not await verify_user_org_membership(resolve_acting_user_id(current_user), org.id, db_session):
        raise HTTPException(status_code=403, detail="User is not a member of this organization")

    # Both the activity uuid and the content are caller-supplied, so membership
    # alone let any org member (a learner included) overwrite the body of
    # every activity in the org. Demand the same rights the regular activity
    # update path does.
    await require_activity_write_access(request, activity, current_user, db_session)

    # Direct update using SQLAlchemy ORM
    try:
        # Update activity directly - ensure fresh reference
        logger.info("[Save Activity Content] Updating activity.content...")

        # Set content directly on the model. The version moves so a collab
        # room (and an editor open in the legacy mode) sees the change.
        activity.content = content
        activity.update_date = str(datetime.now())
        activity.current_version = (activity.current_version or 1) + 1

        # Explicitly mark as modified to ensure SQLAlchemy tracks the change
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(activity, "content")

        # Add and commit
        db_session.add(activity)
        await db_session.commit()

        logger.info("[Save Activity Content] Commit completed")

        # Verify by re-fetching with a fresh query
        db_session.expire_all()  # Clear any cached data
        statement = select(Activity).where(Activity.activity_uuid == activity_uuid)
        verified_activity = (await db_session.execute(statement)).scalars().first()

        if verified_activity:
            notify_collab_content_changed(verified_activity, current_user)
        if verified_activity and verified_activity.content:
            content_keys = list(verified_activity.content.keys()) if isinstance(verified_activity.content, dict) else 'N/A'
            content_size = len(json.dumps(verified_activity.content)) if verified_activity.content else 0
            logger.info(f"[Save Activity Content] Verified from DB - content keys: {content_keys}, size: {content_size} bytes")
        else:
            logger.warning("[Save Activity Content] Verification failed - content is empty!")
            logger.warning(f"[Save Activity Content] Verified activity content: {verified_activity.content if verified_activity else 'None'}")

        logger.info("[Save Activity Content] === SUCCESS ===")
        return {"success": True, "activity_uuid": activity_uuid}
    except Exception as e:
        logger.error("[Save Activity Content] === FAILED ===")
        logger.error(f"[Save Activity Content] Error: {e}")
        import traceback
        logger.error(f"[Save Activity Content] Traceback: {traceback.format_exc()}")
        await db_session.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to save content: {str(e)}")


@router.get(
    "/courseplanning/session/{session_uuid}",
    response_model=CoursePlanningSessionResponse,
    summary="Get course planning session state",
    description="Return the current state of a course planning session, including the current plan, iteration counts, message history, and any linked course.",
    responses={
        200: {"description": "Course planning session state.", "model": CoursePlanningSessionResponse},
        401: {"description": "Authentication required"},
        404: {"description": "Session not found"},
    },
)
async def get_session_state(
    session_uuid: str,
    current_user: PublicUser | AnonymousUser | APITokenUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> CoursePlanningSessionResponse:
    """
    Get the current state of a course planning session.
    """
    session = _load_owned_session(session_uuid, current_user)

    # Cross-tenant IDOR guard: without this, any authenticated user can read
    # ANY planning session by UUID, leaking another org's full course plan and
    # the entire AI message history. Require membership of the session's org.
    if not await verify_user_org_membership(
        resolve_acting_user_id(current_user), session.org_id, db_session
    ):
        raise HTTPException(status_code=404, detail="Session not found")

    return CoursePlanningSessionResponse(
        session_uuid=session.session_uuid,
        planning_iteration_count=session.planning_iteration_count,
        max_planning_iterations=session.max_planning_iterations,
        current_plan=session.current_plan,
        message_history=[
            CoursePlanningMessage(role=msg.role, content=msg.content)
            for msg in session.message_history
        ],
        course_id=session.course_id,
    )
