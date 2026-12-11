import os
from typing import Optional
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.ee_hooks import get_ee_module
from src.core.events.database import get_db_session
from src.db.organizations import Organization
from src.db.user_organizations import UserOrganization
from src.db.users import User
from src.security.rbac.constants import ADMIN_ROLE_ID
from src.services.marketing.loops import record_org_admin_in_loops
from src.services.plans.apply import VALID_PLANS, apply_org_plan  # noqa: F401  (VALID_PLANS re-exported)


# ============================================================================
# Internal router (cloud internal-key auth)
# ============================================================================

async def verify_cloud_internal_key(x_internal_key: str = Header(...)):
    """Mirror of the custom_domains internal-key check (X-Internal-Key / CLOUD_INTERNAL_KEY)."""
    expected_key = os.getenv("CLOUD_INTERNAL_KEY", "")
    if (
        not expected_key
        or not x_internal_key
        or not secrets.compare_digest(x_internal_key.encode(), expected_key.encode())
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid internal API key",
        )


internal_router = APIRouter(dependencies=[Depends(verify_cloud_internal_key)])


class UpdateOrgPlanRequest(BaseModel):
    org_id: int
    plan: str


class UpdateOrgPlanResponse(BaseModel):
    detail: str
    org_id: int
    plan: str
    # For billing's conversion analytics (no personal data): whether this
    # purchase ended a running trial, and how old the org is.
    trial_converted: bool = False
    org_age_days: Optional[int] = None
    # Set when the plan was left alone because another channel bills the org.
    managed_by: Optional[str] = None


@internal_router.put(
    "/update_org_plan",
    response_model=UpdateOrgPlanResponse,
    summary="Update an organization's SaaS plan",
    description=(
        "Set the cloud plan for an organization. Protected by the internal "
        "cloud key (X-Internal-Key header). Reuses the org config service to "
        "persist the new plan into the existing organization config."
    ),
    responses={
        200: {"description": "Plan updated", "model": UpdateOrgPlanResponse},
        403: {"description": "Invalid internal API key"},
        404: {"description": "Organization or organization config not found"},
        422: {"description": "Invalid plan name"},
    },
)
async def api_update_org_plan(
    request: Request,
    body: UpdateOrgPlanRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> UpdateOrgPlanResponse:
    # An organization paid through AWS Marketplace (an EE integration) has its
    # plan set by its AWS entitlement. Stripe billing (webhook, reconcile cron)
    # knows nothing of it and would otherwise move it to Free for having no
    # Stripe subscription.
    aws = get_ee_module("ee.services.aws_marketplace.service")
    managed = await aws.aws_managed_plan(db_session, body.org_id) if aws else None
    if managed is not None:
        return UpdateOrgPlanResponse(
            detail="Plan managed by AWS Marketplace; unchanged",
            org_id=body.org_id,
            plan=managed,
            managed_by="aws_marketplace",
        )

    applied = await apply_org_plan(request, db_session, body.org_id, body.plan)
    return UpdateOrgPlanResponse(
        detail="Organization plan updated",
        org_id=body.org_id,
        plan=body.plan,
        trial_converted=applied.trial_converted,
        org_age_days=_age_days(applied.org_created),
    )


def _age_days(creation_date: Optional[str]) -> Optional[int]:
    """Whole days since the org was created (creation_date is a naive string)."""
    from datetime import datetime

    try:
        created = datetime.fromisoformat(str(creation_date))
    except (TypeError, ValueError):
        return None
    return max(0, (datetime.now() - created.replace(tzinfo=None)).days)


class ReconcileAdminsResponse(BaseModel):
    detail: str
    admins_synced: int


@internal_router.post(
    "/reconcile_loops_admins",
    response_model=ReconcileAdminsResponse,
    summary="Backfill existing org admins into the Loops marketing audience",
    description=(
        "Enumerate every current org ADMIN (role_id=1) across all organizations "
        "and ensure each is on the Loops mailing list. Idempotent: Loops "
        "contact upsert means re-running is safe. Protected by the internal "
        "cloud key (X-Internal-Key header). Best-effort & SaaS-only; a no-op "
        "when LOOPS_API_KEY is unset. The sync itself is fire-and-forget, so a "
        "200 means the sync was scheduled for each admin, not that Loops "
        "acknowledged every contact."
    ),
    responses={
        200: {"description": "Reconcile scheduled", "model": ReconcileAdminsResponse},
        403: {"description": "Invalid internal API key"},
    },
)
async def api_reconcile_loops_admins(
    db_session: AsyncSession = Depends(get_db_session),
) -> ReconcileAdminsResponse:
    # One admin can administer several orgs; de-dupe by user so each contact is
    # upserted once. We pick a representative org_slug per user (their first
    # admin membership) purely as a contact property; Loops keys on email.
    rows = (
        await db_session.execute(
            select(User, Organization.slug)
            .join(UserOrganization, UserOrganization.user_id == User.id)
            .join(Organization, Organization.id == UserOrganization.org_id)
            .where(UserOrganization.role_id == ADMIN_ROLE_ID)
        )
    ).all()

    seen: set[int] = set()
    synced = 0
    for user, org_slug in rows:
        if user is None or user.id in seen or not user.email:
            continue
        seen.add(user.id)
        record_org_admin_in_loops(
            email=user.email,
            org_slug=org_slug,
            first_name=getattr(user, "first_name", None),
            last_name=getattr(user, "last_name", None),
        )
        synced += 1

    return ReconcileAdminsResponse(
        detail="Loops admin reconcile scheduled",
        admins_synced=synced,
    )


class FastForwardTrialRequest(BaseModel):
    days: float


@internal_router.post(
    "/trials/run",
    summary="Run the trial job now",
    description=(
        "Moves organizations whose trial ran out to the Free plan, then sends any "
        "trial email that is due. The same job runs hourly inside the API; this "
        "runs it on demand. Idempotent. Protected by the internal cloud key."
    ),
    responses={200: {"description": "Orgs moved to Free and emails sent"}, 403: {"description": "Invalid internal API key"}},
)
async def api_run_trial_job(db_session: AsyncSession = Depends(get_db_session)) -> dict:
    from src.services.plans.scheduler import run_once

    return await run_once(db_session)


@internal_router.post(
    "/trials/{org_id}/fast_forward",
    summary="Move a trial forward in time",
    description=(
        "Shifts an organization's trial start and end dates `days` into the past "
        "and runs the trial job, as if that much time had passed. For staging and "
        "end-to-end tests of the trial emails and the move to Free. Protected by "
        "the internal cloud key."
    ),
    responses={
        200: {"description": "The trial after the shift, and what the job did"},
        403: {"description": "Invalid internal API key"},
        404: {"description": "Organization has no trial"},
    },
)
async def api_fast_forward_trial(
    org_id: int,
    body: FastForwardTrialRequest,
    db_session: AsyncSession = Depends(get_db_session),
) -> dict:
    from datetime import timedelta

    from src.services.plans.scheduler import run_once
    from src.services.plans.trial import get_trial, trial_state

    trial = await get_trial(db_session, org_id)
    if trial is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization has no trial")
    shift = timedelta(days=body.days)
    trial.started_at = trial.started_at - shift
    trial.ends_at = trial.ends_at - shift
    db_session.add(trial)
    await db_session.commit()
    job = await run_once(db_session)
    await db_session.refresh(trial)
    return {"trial": trial_state(trial), "job": job}


class SendBillingEmailRequest(BaseModel):
    template: str
    to: list[str]
    context: dict = {}


@internal_router.post(
    "/send_billing_email",
    summary="Send a Stripe billing email through the shared mail pipeline",
    description=(
        "Used by the web app's Stripe webhook so billing mail renders with the "
        "same templates and goes through the same provider as every other "
        "email. Only the billing templates are accepted. Protected by the "
        "internal cloud key (X-Internal-Key header)."
    ),
)
async def send_billing_email_internal(body: SendBillingEmailRequest):
    from src.services.email.pipeline import asend_email
    from src.services.email.templates.billing import WEB_BILLING_TEMPLATES

    if body.template not in WEB_BILLING_TEMPLATES:
        raise HTTPException(status_code=400, detail="Unknown billing email template")
    recipients = list(dict.fromkeys(e.strip() for e in body.to if e and "@" in e))[:20]
    context = dict(body.context)
    if context.get("org_slug") and not context.get("billing_url"):
        from src.services.email.utils import get_org_signup_base_url

        base = await get_org_signup_base_url(str(context["org_slug"]))
        if base:
            context["billing_url"] = f"{base.rstrip('/')}/dash/org/settings/plan"
    sent = 0
    for to in recipients:
        if await asend_email(body.template, to, context, critical=False) is not False:
            sent += 1
    return {"sent": sent, "recipients": len(recipients)}
