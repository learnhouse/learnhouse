"""AI interactive-scenario generation endpoints (editor `scenarios` block).

Non-streaming, structured-output generation so the returned scenario is always
schema-valid and safe to insert. Same guard/credit ordering as the other AI routers.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.events.database import get_db_session
from src.db.ai.generations import AIGenerationKind
from src.db.courses.activities import Activity
from src.db.courses.courses import Course
from src.db.organizations import Organization
from src.db.users import PublicUser
from src.security.auth import get_authenticated_user, resolve_acting_user_id
from src.services.ai import metering, pricing
from src.security.org_auth import is_org_member, enforce_org_mfa, require_org_create_permission
from src.security.rbac import check_resource_access, AccessAction
from src.services.ai.base import chat_session_belongs_to_user
from src.services.ai.generations import (
    delete_generation,
    list_generations,
    record_generation,
)
from src.services.ai.llm import AINotConfiguredError, resolve_model_for_org
from src.services.ai.scenario import generate_scenario
from src.services.ai.schemas.scenario import (
    AIScenarioHistoryItem,
    GenerateScenarioRequest,
    GenerateScenarioResponse,
)
from src.services.security.rate_limiting import enforce_ai_rate_limit

logger = logging.getLogger(__name__)

router = APIRouter()

# Published price (src/services/ai/pricing.py); the charge is metered.
SCENARIO_CREDIT_COST = pricing.FEATURES["scenario_generation"].credits


async def _authorize_org(org_id: int, user: PublicUser, db_session: AsyncSession) -> Organization:
    org = (
        await db_session.execute(select(Organization).where(Organization.id == org_id))
    ).scalars().first()
    if not org or org.id is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    if not await is_org_member(user.id, org.id, db_session):
        raise HTTPException(status_code=403, detail="User is not a member of this organization")
    # Org-wide two-factor policy, applied after the membership gate.
    await enforce_org_mfa(user.id, org.id, db_session)
    return org


async def _load_activity_content(
    activity_uuid: str, org_id: int, db_session: AsyncSession
) -> tuple[dict | None, int | None, str | None]:
    activity = (
        await db_session.execute(
            select(Activity).where(Activity.activity_uuid == activity_uuid)
        )
    ).scalars().first()
    if not activity:
        return None, None, None
    course = (
        await db_session.execute(select(Course).where(Course.id == activity.course_id))
    ).scalars().first()
    if not course or course.org_id != org_id:
        return None, None, None
    return (activity.content or None), activity.id, course.course_uuid


@router.post(
    "/scenario/generate",
    response_model=GenerateScenarioResponse,
    summary="Generate an interactive scenario for the editor",
    responses={
        200: {"description": "Scenario generated.", "model": GenerateScenarioResponse},
        403: {"description": "Not an org member, AI disabled, or insufficient credits"},
        404: {"description": "Organization not found"},
    },
)
async def api_generate_scenario(
    request: Request,
    body: GenerateScenarioRequest,
    current_user: PublicUser = Depends(get_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> GenerateScenarioResponse:
    if not (body.prompt or "").strip():
        raise HTTPException(status_code=400, detail="A prompt is required")

    org = await _authorize_org(body.org_id, current_user, db_session)
    assert org.id is not None

    activity_content: dict | None = None
    activity_id: int | None = None
    if body.activity_uuid:
        activity_content, activity_id, course_uuid = await _load_activity_content(
            body.activity_uuid, org.id, db_session
        )
        # Grounding on an activity's (possibly draft or paid) content is an
        # authoring action: require edit rights on the course, as quiz does.
        if not course_uuid:
            # Unknown activity: don't fall through to a path with no gate.
            raise HTTPException(status_code=404, detail="Activity not found")
        await check_resource_access(
            request, db_session, current_user, course_uuid, AccessAction.UPDATE
        )
    else:
        # Scenarios are editor blocks: creating one takes course-author rights.
        await require_org_create_permission(current_user, org.id, db_session, "courses")

    # A refine turn may only continue the caller's own session, checked
    # before any credit is reserved.
    acting_user_id = resolve_acting_user_id(current_user)
    if body.session_uuid and not chat_session_belongs_to_user(body.session_uuid, acting_user_id):
        raise HTTPException(status_code=404, detail="Session not found")

    enforce_ai_rate_limit(current_user.id, org.id)
    async with metering.charge("scenario_generation", org_id=org.id, db=db_session, user_id=current_user.id):
        model_name = await resolve_model_for_org(org.id, db_session, purpose="planning")
        # Hand the pooled connection back for the model call: nothing is
        # pending, and holding it idle in a transaction for the whole
        # generation starved the pool when several ran at once. The
        # session checks a connection out again when it next needs one.
        await db_session.commit()

        try:
            block, session_uuid = await generate_scenario(
                org_id=org.id,
                prompt=body.prompt,
                model_name=model_name,
                activity_content=activity_content,
                num_scenarios=body.num_scenarios,
                session_uuid=body.session_uuid,
                user_id=acting_user_id,
            )
        except AINotConfiguredError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except Exception:
            logger.exception("Scenario generation failed")
            raise HTTPException(status_code=502, detail="Scenario generation failed. Please try again.")

        if not block.get("scenarios"):
            raise HTTPException(status_code=502, detail="The model returned no scenarios. Try rephrasing.")

        record = await record_generation(
            db_session,
            kind=AIGenerationKind.SCENARIO,
            org_id=org.id,
            user_id=current_user.id,
            prompt=body.prompt.strip(),
            result=block,
            session_uuid=session_uuid,
            activity_id=activity_id,
        )

    return GenerateScenarioResponse(
        ai_generation_uuid=record.ai_generation_uuid,
        session_uuid=session_uuid,
        scenario=block,
    )


@router.get(
    "/scenario/history",
    response_model=list[AIScenarioHistoryItem],
    summary="List AI scenario generation history",
)
async def api_list_scenario_history(
    org_id: int,
    limit: int = 30,
    offset: int = 0,
    current_user: PublicUser = Depends(get_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> list[AIScenarioHistoryItem]:
    await _authorize_org(org_id, current_user, db_session)
    rows = await list_generations(
        db_session,
        org_id=org_id,
        user_id=current_user.id,
        kind=AIGenerationKind.SCENARIO,
        limit=limit,
        offset=offset,
    )
    return [
        AIScenarioHistoryItem(
            ai_generation_uuid=r.ai_generation_uuid,
            session_uuid=r.session_uuid,
            prompt=r.prompt,
            scenario=r.result or {},
            creation_date=r.creation_date,
        )
        for r in rows
    ]


@router.delete(
    "/scenario/history/{ai_generation_uuid}",
    summary="Delete an AI scenario generation from history",
)
async def api_delete_scenario_history(
    ai_generation_uuid: str,
    current_user: PublicUser = Depends(get_authenticated_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> dict:
    deleted = await delete_generation(
        db_session, ai_generation_uuid=ai_generation_uuid, user_id=current_user.id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Generation not found")
    return {"detail": "deleted"}
