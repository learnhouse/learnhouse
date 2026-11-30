import logging
from typing import Any, Dict, Optional, Tuple
from fastapi import Depends, HTTPException, Request
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from src.services.ai import metering
from src.db.courses.courses import Course, CourseRead
from src.core.events.database import get_db_session
from src.db.users import PublicUser
from src.db.courses.activities import Activity, ActivityRead
from src.security.auth import get_current_user, resolve_acting_user_id
from src.security.org_auth import enforce_org_mfa, is_org_member
from src.services.ai.base import (
    ask_ai,
    chat_session_belongs_to_user,
    get_chat_session_history,
    save_message_to_history,
)
from src.services.ai.llm import model_for_tier
from src.services.ai.llm.errors import ai_error_message, is_quota_error
from src.services.ai.lesson_context import ask_ai_system_prompt, lesson_text
from src.services.ai.rag.access import can_read_activity
from src.services.courses.activities.dynamic_context import render_for_reader

from src.services.ai.schemas.ai import (
    ActivityAIChatSessionResponse,
    SendActivityAIChatMessage,
    StartActivityAIChatSession,
)

logger = logging.getLogger(__name__)


async def track_ai_message(
    org_id: int | None,
    user_id: int | None,
    surface: str,
    model: str,
    course_uuid: str | None = None,
    activity_uuid: str | None = None,
) -> None:
    """``ai_message_sent`` once a chat turn got an answer (failed or empty turns
    are refunded and not counted)."""
    if not org_id:
        return
    from src.services.analytics import events as analytics_events
    from src.services.analytics.analytics import track

    properties = {"surface": surface, "model": model}
    if course_uuid:
        properties["course_uuid"] = course_uuid
    if activity_uuid:
        properties["activity_uuid"] = activity_uuid
    await track(
        event_name=analytics_events.AI_MESSAGE_SENT,
        org_id=org_id,
        user_id=user_id or 0,
        properties=properties,
    )


async def _authorize_activity_ai_access(
    request: Request,
    course: CourseRead,
    activity: ActivityRead,
    org_id: int,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> None:
    """Gate activity AI chat on the owning organization and course.

    ``activity_uuid`` is client-supplied, so without this any authenticated
    user could stream another org's activity content back through the model,
    and have that org billed for the credit. Must run before rate limiting and
    credit reservation so an unauthorized caller never spends the victim's quota.
    """
    acting_user_id = resolve_acting_user_id(current_user)
    if not await is_org_member(acting_user_id, org_id, db_session):
        raise HTTPException(
            status_code=403,
            detail="You are not a member of this organization",
        )
    await enforce_org_mfa(acting_user_id, org_id, db_session)
    # Course READ alone is not enough: the activity's content goes into the
    # model context, so drafts, chapter/activity locks and paid access apply
    # exactly as they do when the activity is opened directly.
    if activity.id is None or not await can_read_activity(
        request, current_user, course, activity.id, db_session
    ):
        raise HTTPException(
            status_code=403,
            detail="You do not have access to this activity",
        )


def _require_own_chat_session(aichat_uuid: str, current_user: PublicUser) -> None:
    """404 unless the client-supplied session belongs to the caller.

    The session uuid is echoed to the browser in every SSE event, so another
    user's uuid is easy to come by; without this a caller could read someone
    else's turns through the model and append to their history. Same rule as
    the RAG router.
    """
    if not chat_session_belongs_to_user(aichat_uuid, resolve_acting_user_id(current_user)):
        raise HTTPException(status_code=404, detail="Chat session not found")


async def _get_activity_and_course_info(
    activity_uuid: str,
    db_session: AsyncSession,
    request: Request,
    current_user: PublicUser,
) -> Tuple[ActivityRead, CourseRead, int]:
    """Load the activity and its course, and authorize the caller.

    Returns ``(activity, course, org_id)``. One query loads both rows; the
    course's author list is never read here, so it is not loaded.
    """
    row = (await db_session.execute(
        select(Activity, Course)
        .join(Course, Course.id == Activity.course_id)  # type: ignore[arg-type]
        .where(Activity.activity_uuid == activity_uuid)
    )).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Activity not found")

    activity = ActivityRead.model_validate(row[0])
    course = CourseRead(**row[1].model_dump(), authors=[])

    # F5: authorize before serializing any of the activity's content into the
    # model context, and before the callers rate-limit / reserve credits.
    await _authorize_activity_ai_access(
        request, course, activity, course.org_id, current_user, db_session
    )
    return activity, course, course.org_id


async def _lesson_prompt(
    request: Request,
    course: CourseRead,
    activity: ActivityRead,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> Tuple[str, str]:
    """``(instructions, lesson text)`` for one turn. The lesson is read as this
    reader sees it: the model must not quote a conditional block the learner
    can't see."""
    content = await render_for_reader(
        request, activity.content, course=course, current_user=current_user,
        db_session=db_session, activity_name=activity.name, activity_uuid=activity.activity_uuid,
    )
    lesson = await lesson_text(activity, content, db_session)
    return ask_ai_system_prompt(course, activity), lesson


async def _answer_activity_chat(
    request: Request,
    activity_uuid: str,
    aichat_uuid: Optional[str],
    user_message: str,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> ActivityAIChatSessionResponse:
    """One non-streaming turn. ``aichat_uuid`` None starts a new session."""
    activity, course, org_id = await _get_activity_and_course_info(
        activity_uuid, db_session, request, current_user
    )
    if aichat_uuid is not None:
        _require_own_chat_session(aichat_uuid, current_user)
    user_id = resolve_acting_user_id(current_user)

    # F-9: per-user + per-org rate limit before any compute / credit spend.
    # Resolve through helper so API tokens bucket under their creator rather
    # than all sharing user_id=0.
    from src.services.security.rate_limiting import enforce_ai_rate_limit
    enforce_ai_rate_limit(user_id, org_id)

    # Reserve credit atomically before the AI call; refund on failure.
    async with metering.charge("ask_ai", org_id=org_id, db=db_session, user_id=user_id):
        message, lesson = await _lesson_prompt(request, course, activity, current_user, db_session)
        ai_model = model_for_tier("standard")
        chat_session = get_chat_session_history(aichat_uuid)
        try:
            response = await ask_ai(
                user_message, chat_session["message_history"], lesson, message, ai_model,
            )
        except Exception as e:
            # Raising out of the charge refunds the reserved credit.
            (logger.warning if is_quota_error(e) else logger.error)(
                "AI service error in activity chat: %s", e
            )
            raise HTTPException(status_code=503, detail={"code": "AI_UNAVAILABLE", "message": ai_error_message(e, "AI service is temporarily unavailable")})

        # Save the message exchange to history (and record who owns the session)
        save_message_to_history(
            chat_session["aichat_uuid"], user_message, response["output"],
            user_id=user_id, course_uuid=course.course_uuid, org_id=org_id,
        )
        await track_ai_message(
            org_id, user_id, "activity_chat", ai_model,
            course_uuid=course.course_uuid, activity_uuid=activity.activity_uuid,
        )

    return ActivityAIChatSessionResponse(
        aichat_uuid=chat_session["aichat_uuid"],
        activity_uuid=activity.activity_uuid,
        message=response["output"],
    )


async def ai_start_activity_chat_session(
    request: Request,
    chat_session_object: StartActivityAIChatSession,
    current_user: PublicUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ActivityAIChatSessionResponse:
    """
    Start a new AI Chat session with a Course Activity
    """
    return await _answer_activity_chat(
        request, chat_session_object.activity_uuid, None,
        chat_session_object.message, current_user, db_session,
    )


async def ai_send_activity_chat_message(
    request: Request,
    chat_session_object: SendActivityAIChatMessage,
    current_user: PublicUser = Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ActivityAIChatSessionResponse:
    """
    Send a message in an existing AI Chat session with a Course Activity
    """
    return await _answer_activity_chat(
        request, chat_session_object.activity_uuid, chat_session_object.aichat_uuid,
        chat_session_object.message, current_user, db_session,
    )


async def _prepare_activity_chat_stream(
    request: Request,
    activity_uuid: str,
    aichat_uuid: Optional[str],
    user_message: str,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> Dict[str, Any]:
    """Everything a streamed turn needs, with its credit reserved. The stream
    settles the meter (src/routers/ai/ai.py), refunded if it produces nothing."""
    activity, course, org_id = await _get_activity_and_course_info(
        activity_uuid, db_session, request, current_user
    )
    if aichat_uuid is not None:
        _require_own_chat_session(aichat_uuid, current_user)
    user_id = resolve_acting_user_id(current_user)

    # F-9: per-user + per-org rate limit before any compute / credit spend.
    # Resolve through helper so API tokens bucket under their creator rather
    # than all sharing user_id=0.
    from src.services.security.rate_limiting import enforce_ai_rate_limit
    enforce_ai_rate_limit(user_id, org_id)

    # Atomic credit reservation to prevent concurrent over-use. Lesson text is
    # read after it, so a refused request (rate limit, no credits) skips that work.
    meter = await metering.start("ask_ai", org_id=org_id, db=db_session, user_id=user_id)
    try:
        message, lesson = await _lesson_prompt(request, course, activity, current_user, db_session)
        chat_session = get_chat_session_history(aichat_uuid)
    except BaseException:
        await meter.settle(failed=True)
        raise

    return {
        "meter": meter,
        "chat_session": chat_session,
        "activity": activity,
        "course": course,
        "ai_model": model_for_tier("standard"),
        "ai_friendly_text": lesson,
        "message": message,
        "user_message": user_message,
    }


async def ai_start_activity_chat_session_stream(
    request: Request,
    chat_session_object: StartActivityAIChatSession,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> Dict[str, Any]:
    """
    Start a new AI Chat session with streaming response.
    Returns context needed for streaming.
    """
    return await _prepare_activity_chat_stream(
        request, chat_session_object.activity_uuid, None,
        chat_session_object.message, current_user, db_session,
    )


async def ai_send_activity_chat_message_stream(
    request: Request,
    chat_session_object: SendActivityAIChatMessage,
    current_user: PublicUser,
    db_session: AsyncSession,
) -> Dict[str, Any]:
    """
    Send a message in an existing AI Chat session with streaming response.
    Returns context needed for streaming.
    """
    return await _prepare_activity_chat_stream(
        request, chat_session_object.activity_uuid, chat_session_object.aichat_uuid,
        chat_session_object.message, current_user, db_session,
    )
