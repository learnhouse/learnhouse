from fastapi import APIRouter, Depends
from src.routers import admin as admin_router_module
from src.routers import code_execution
from src.routers import code_submissions
from src.routers import health
from src.routers import instance
from src.routers import plans
from src.routers import onboarding as onboarding_router_module
from src.routers import usergroups
from src.routers import usergroups_manage
from src.routers import editor_templates as editor_templates_router_module
from src.routers import editor_variables as editor_variables_router_module
from src.routers import dev, trail, users, auth, orgs, roles, search
from src.routers import mfa as mfa_router_module
from src.routers import monitoring
from src.routers import nudges as nudges_router_module
from src.routers import stream
from src.routers import seo as seo_router_module
from src.routers import landing as landing_router_module
from src.routers import api_tokens
from src.routers import mcp_oauth
from src.routers import calendar as calendar_router_module
from src.routers import notifications as notifications_router_module
from src.routers import moderation as moderation_router_module
from src.routers import webhooks
from src.routers.integrations import zapier as zapier_integration
from src.routers.ai import ai, magicblocks, courseplanning, rag, images, quiz, assignment_gen, scenario, audio
from src.routers.orgs import ai_credits
from src.routers.orgs import custom_domains
from src.routers.orgs import packs
from src.routers.orgs import org_plan
from src.routers.orgs import member_panel as member_panel_router
from src.routers.orgs import invitations as invitations_router
from src.routers.orgs import plan_overview as plan_overview_router
from src.routers.courses import chapters, courses, assignments, certifications
from src.routers.folders import folders as folders_router_module
from src.routers.paths import paths as paths_router_module
from src.routers.messaging import messaging as messaging_router_module
from src.routers.media import media as media_router_module
from src.routers.courses import migration as migration_router_module
from src.routers.courses import peer_review as peer_review_router_module
from src.routers.communities import communities as communities_router_module
from src.routers.communities import discussions as discussions_router_module
from src.routers.courses.activities import activities, blocks
from src.routers.courses.activities import collab as activity_collab_router_module
from src.routers.courses.activities import comments as activity_comments_router_module
from src.routers.courses import contributions as contributions_router_module
from src.routers import learner_notes as learner_notes_router_module
from src.routers.courses import translations as course_translations_router_module
from src.routers.podcasts import podcasts as podcasts_router_module
from src.routers.podcasts import episodes as episodes_router_module
from src.core.ee_hooks import register_ee_routers
from src.core.deployment_mode import get_deployment_mode
from src.services.dev.dev import isDevModeEnabledOrRaise
from src.routers.utils import router as utils_router
from src.security.auth import get_current_user
from src.security.api_token_utils import (
    get_authenticated_non_api_token_user,
    require_authenticated_user_or_api_token,
    require_non_api_token_user,
)
from src.security.features_utils.plan_check import require_plan, require_plan_for_certifications, require_plan_for_community, require_plan_for_usergroups, require_plan_for_paths


v1_router = APIRouter(prefix="/api/v1")

# Helper dependency to reject API token access (still admits AnonymousUser;
# use on routers that contain at least one deliberately-public endpoint).
async def get_non_api_token_user(user = Depends(get_current_user)):
    """Dependency that rejects API token access."""
    return await require_non_api_token_user(user)


# Alias used by routers that have zero public endpoints. Requires a real
# authenticated session AND rejects API tokens. See F-2 in the security
# audit for context: the plain ``get_non_api_token_user`` silently admits
# anonymous callers, which is the wrong default for admin-only or
# billing/compute-sensitive routes.
require_authenticated_user = get_authenticated_non_api_token_user

# API Routes
v1_router.include_router(
    users.router,
    prefix="/users",
    tags=["users"],
    dependencies=[Depends(get_non_api_token_user)]
)
# User groups v2 (rules, nesting, managers, codes, progress...). Same
# dependencies as the CRUD routes below; mounted first so its literal paths
# (/join, /org/{id}/...) never fall into the /{usergroup_id} routes.
v1_router.include_router(
    usergroups_manage.router,
    prefix="/usergroups",
    tags=["usergroups"],
    dependencies=[
        Depends(require_authenticated_user_or_api_token),
        Depends(require_plan_for_usergroups("standard", "User Groups", feature="usergroups")),
    ],
)
v1_router.include_router(
    usergroups.router,
    prefix="/usergroups",
    tags=["usergroups"],
    # Admit API tokens (headless enrollment/usergroup management) while still
    # rejecting anonymous callers, same pattern as /assignments. `usergroups`
    # is already an allowed API-token resource type in the RBAC layer
    # (rbac.py authorization_verify_api_token_permissions), and every handler
    # authorizes through usergroups.rbac_check, which has an APITokenUser branch
    # enforcing the token's usergroups rights + org boundary. The two handlers
    # that authorize against a placeholder uuid (create, get-by-resource) get an
    # explicit token org-boundary check in the service layer.
    dependencies=[
        Depends(require_authenticated_user_or_api_token),
        Depends(require_plan_for_usergroups("standard", "User Groups", feature="usergroups")),
    ],
)
v1_router.include_router(auth.router, prefix="/auth", tags=["auth"])
# Two-factor: enrollment/management plus the /auth/login/mfa challenge.
v1_router.include_router(mfa_router_module.router, prefix="/auth", tags=["auth"])
# Signing a television in from a phone.
from src.routers import device_link as device_link_router_module  # noqa: E402

v1_router.include_router(device_link_router_module.router, prefix="/auth/devices", tags=["auth"])
# The open impersonation's own controls (status / end).
from src.routers import impersonation as impersonation_router_module  # noqa: E402

v1_router.include_router(impersonation_router_module.router, prefix="/auth/impersonation", tags=["auth"])
v1_router.include_router(
    orgs.router,
    prefix="/orgs",
    tags=["orgs"],
    dependencies=[Depends(get_non_api_token_user)]
)
# Invitations and invite codes (session users only; admins and maintainers).
v1_router.include_router(
    invitations_router.router,
    prefix="/orgs",
    tags=["orgs"],
    dependencies=[Depends(require_authenticated_user)]
)
# The member side panel on the dashboard Users page (session users only).
v1_router.include_router(
    member_panel_router.router,
    prefix="/orgs",
    tags=["orgs"],
    dependencies=[Depends(get_non_api_token_user)]
)
v1_router.include_router(
    ai_credits.router,
    prefix="/orgs",
    tags=["ai-credits"],
    dependencies=[Depends(require_authenticated_user)]
)
# Settings → Plan & usage (admins and maintainers, session users only).
v1_router.include_router(
    plan_overview_router.router,
    prefix="/orgs",
    tags=["orgs"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    roles.router,
    prefix="/roles",
    tags=["roles"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    api_tokens.router,
    prefix="/orgs",
    tags=["api-tokens"],
    dependencies=[Depends(require_authenticated_user), Depends(require_plan("pro", "API Access", feature="api_tokens"))]
)
v1_router.include_router(mcp_oauth.router, prefix="/mcp", tags=["mcp"])
v1_router.include_router(
    webhooks.router,
    prefix="/orgs",
    tags=["webhooks"],
    dependencies=[Depends(require_authenticated_user), Depends(require_plan("pro", "Webhooks", feature="webhooks"))]
)
v1_router.include_router(
    zapier_integration.router,
    prefix="/integrations/zapier",
    tags=["integrations", "zapier"],
)
v1_router.include_router(
    custom_domains.router,
    prefix="/orgs",
    tags=["custom-domains"],
    dependencies=[Depends(require_authenticated_user), Depends(require_plan("pro", "Custom Domains", feature="custom_domains"))]
)
# Public domain resolution endpoint (no auth required)
v1_router.include_router(
    custom_domains.public_router,
    prefix="/orgs",
    tags=["custom-domains"],
)
# Public unsubscribe endpoints (no auth: the HMAC token in the link is the
# authorisation; a nudge recipient may have no session at all)
v1_router.include_router(
    nudges_router_module.public_router,
    prefix="/emails",
    tags=["emails"],
)
# Email delivery feedback from the provider (protected by a shared secret).
# Bounces and complaints have to reach us or a dead address is mailed forever.
v1_router.include_router(
    nudges_router_module.internal_router,
    prefix="/internal/emails",
    tags=["emails-internal"],
)
# Internal domain listing endpoint (protected by internal key)
v1_router.include_router(
    custom_domains.internal_router,
    prefix="/internal",
    tags=["custom-domains-internal"],
)
# Internal packs endpoint (protected by platform key)
v1_router.include_router(
    packs.internal_router,
    prefix="/internal/packs",
    tags=["packs-internal"],
)
# Org-facing packs endpoint (user auth, admin only)
v1_router.include_router(
    packs.router,
    prefix="/orgs",
    tags=["packs"],
    dependencies=[Depends(require_authenticated_user)],
)
# Internal cloud plan-state endpoint (protected by cloud internal key).
# SaaS-only: absent in oss/ee deployments. Extracted into a function so the
# SaaS-only branch is unit-testable without reloading the module.
def _mount_saas_only_routers(target_router: APIRouter) -> None:
    if get_deployment_mode() == 'saas':
        target_router.include_router(
            org_plan.internal_router,
            prefix="/cloud_internal",
            tags=["cloud-internal"],
        )


_mount_saas_only_routers(v1_router)
v1_router.include_router(
    blocks.router,
    prefix="/blocks",
    tags=["blocks"],
    # Mixed router: public course pages legitimately fetch block media as
    # anonymous visitors. Anonymous access is gated per-handler: GET block
    # handlers run RBAC + org-membership checks in the service layer; POST
    # block handlers (creates) require ownership via check_resource_access.
    dependencies=[Depends(get_non_api_token_user)]
)
v1_router.include_router(
    admin_router_module.router,
    prefix="/admin",
    tags=["admin"],
)
v1_router.include_router(courses.router, prefix="/courses", tags=["courses"])
v1_router.include_router(
    migration_router_module.router,
    prefix="/courses",
    tags=["migration"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(search.router, prefix="/search", tags=["search"])
v1_router.include_router(seo_router_module.router, prefix="/seo", tags=["seo"])
v1_router.include_router(landing_router_module.router, prefix="/landing", tags=["landing"])
# Peer review: registered before the assignments router. Its paths all carry a
# literal "peer-review" segment and never match the /{assignment_uuid} routes,
# but going first keeps it that way if a catch-all is ever added there.
v1_router.include_router(
    peer_review_router_module.router,
    prefix="/assignments",
    tags=["assignments"],
    dependencies=[Depends(require_authenticated_user_or_api_token)]
)
v1_router.include_router(
    assignments.router,
    prefix="/assignments",
    tags=["assignments"],
    # Admit API tokens (headless assignments) while still rejecting anonymous.
    # Individual handlers gate access: authoring + grading go through
    # authorize_assignment_access (assignments rights bucket), while learner
    # /me + submission endpoints keep _block_api_tokens (session-only).
    dependencies=[Depends(require_authenticated_user_or_api_token)]
)
v1_router.include_router(chapters.router, prefix="/chapters", tags=["chapters"])
v1_router.include_router(activities.router, prefix="/activities", tags=["activities"])
v1_router.include_router(
    activity_collab_router_module.router,
    prefix="/activities",
    tags=["activities"],
    dependencies=[Depends(get_non_api_token_user)],
)
v1_router.include_router(
    activity_collab_router_module.internal_router,
    prefix="/activities",
    tags=["activities-internal"],
)
v1_router.include_router(
    activity_collab_router_module.org_router,
    prefix="/orgs",
    tags=["orgs"],
    dependencies=[Depends(get_non_api_token_user)],
)
v1_router.include_router(activity_comments_router_module.router, prefix="/activities", tags=["activity-comments"])
v1_router.include_router(contributions_router_module.router, prefix="/contributions", tags=["contributions"])
# Private learner notes: session users only, every handler scoped to the caller.
v1_router.include_router(
    learner_notes_router_module.router,
    prefix="/notes",
    tags=["learner-notes"],
    dependencies=[Depends(require_authenticated_user)],
)
v1_router.include_router(course_translations_router_module.course_router, prefix="/courses", tags=["course-translations"])
v1_router.include_router(course_translations_router_module.activity_router, prefix="/activities", tags=["course-translations"])
v1_router.include_router(
    editor_templates_router_module.router,
    prefix="/editor-templates",
    tags=["editor-templates"],
    dependencies=[Depends(require_authenticated_user)],
)
v1_router.include_router(
    editor_variables_router_module.router,
    prefix="/editor-variables",
    tags=["editor-variables"],
    dependencies=[Depends(require_authenticated_user)],
)
v1_router.include_router(
    folders_router_module.router, prefix="/folders", tags=["folders"]
)
v1_router.include_router(
    media_router_module.router, prefix="/media", tags=["media"]
)
# Certificate verification first, so /paths/certificates/... never reads as
# a path uuid, and outside the plan gate (see the router module).
v1_router.include_router(
    paths_router_module.certificates_router, prefix="/paths", tags=["paths"]
)
v1_router.include_router(
    paths_router_module.router,
    prefix="/paths",
    tags=["paths"],
    dependencies=[Depends(require_plan_for_paths("pro", "Paths", feature="paths"))],
)
# Messaging gates itself per org (feature + membership) inside the service,
# since most routes only name a conversation, message or agent.
v1_router.include_router(
    messaging_router_module.router, prefix="/messaging", tags=["messaging"]
)
# The signed-in user's notification inbox, push devices and push preferences.
# Personal data only: every route needs a real session.
v1_router.include_router(
    notifications_router_module.router, prefix="/notifications", tags=["notifications"]
)
# Reports and blocks: members report content or people to their org's admins
# and block people. Personal actions, so a real session is required.
v1_router.include_router(
    moderation_router_module.router, prefix="/moderation", tags=["moderation"]
)
v1_router.include_router(
    communities_router_module.router,
    prefix="/communities",
    tags=["communities"],
    dependencies=[Depends(require_plan_for_community("standard", "Communities", feature="communities"))]
)
v1_router.include_router(
    discussions_router_module.router,
    tags=["discussions"],
    dependencies=[Depends(require_plan_for_community("standard", "Communities", feature="communities"))]
)
v1_router.include_router(
    podcasts_router_module.router,
    prefix="/podcasts",
    tags=["podcasts"]
)
v1_router.include_router(
    episodes_router_module.router,
    prefix="/podcasts",
    tags=["podcasts", "episodes"]
)
v1_router.include_router(
    certifications.router,
    prefix="/certifications",
    tags=["certifications"],
    dependencies=[Depends(require_plan_for_certifications("pro", "Certifications", feature="certifications"))]
)
v1_router.include_router(
    calendar_router_module.router,
    prefix="/calendar",
    tags=["calendar"],
    # Personal data only: a real session is required (no anonymous callers,
    # no API tokens). Every source applies its own per-item access checks.
    dependencies=[Depends(require_authenticated_user)],
)
v1_router.include_router(
    trail.router,
    prefix="/trail",
    tags=["trail"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    ai.router,
    prefix="/ai",
    tags=["ai"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    magicblocks.router,
    prefix="/ai",
    tags=["ai", "magicblocks"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    courseplanning.router,
    prefix="/ai",
    tags=["ai", "courseplanning"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    rag.router,
    prefix="/ai",
    tags=["ai", "rag"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    images.router,
    prefix="/ai",
    tags=["ai", "images"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    audio.router,
    prefix="/ai",
    tags=["ai", "audio"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    quiz.router,
    prefix="/ai",
    tags=["ai", "quiz"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    assignment_gen.router,
    prefix="/ai",
    tags=["ai", "assignment-gen"],
    dependencies=[Depends(require_authenticated_user)]
)
v1_router.include_router(
    scenario.router,
    prefix="/ai",
    tags=["ai", "scenario"],
    dependencies=[Depends(require_authenticated_user)]
)
# Org analytics (dashboards, the browser beacon, settings, the per-student
# audit), Plays and boards are mounted by EE.

v1_router.include_router(
    code_execution.router,
    prefix="/code",
    tags=["code-execution"],
    dependencies=[Depends(require_authenticated_user)],
)

v1_router.include_router(
    code_submissions.router,
    prefix="/code/submissions",
    tags=["code_submissions"],
    dependencies=[Depends(require_authenticated_user)],
)

# Instance info (public, no auth)
v1_router.include_router(instance.router, prefix="/instance", tags=["instance"])

# Sentry feedback relay (rejects API tokens; works for both anonymous and
# authenticated callers so the in-app feedback modal keeps working everywhere)
v1_router.include_router(
    monitoring.router,
    prefix="/monitoring",
    tags=["monitoring"],
    dependencies=[Depends(get_non_api_token_user)],
)

# Plan limits (public, no auth; used by frontend pricing pages)
v1_router.include_router(plans.router, prefix="/plans", tags=["plans"])

# Onboarding: one-step org creation, the setup checklist, the plan picker, the
# organizations hub and pending invitations (session users only).
v1_router.include_router(
    onboarding_router_module.router,
    prefix="/onboarding",
    tags=["onboarding"],
    dependencies=[Depends(require_authenticated_user)],
)

# Personal invitation links from invitation emails: public (the invitee may
# have no account yet); API tokens refused.
from src.routers import invite_links as invite_links_router_module  # noqa: E402

v1_router.include_router(
    invite_links_router_module.router,
    prefix="/invite-links",
    tags=["onboarding"],
    dependencies=[Depends(get_non_api_token_user)],
)

# Register EE Routers if available
register_ee_routers(v1_router)

# Tools API: every token-callable agent tool (EE ones included, so after the
# EE routers) as POST /api/v1/tools/{name}, in the API token OpenAPI spec.
from src.routers.tools_api import register_tool_routes  # noqa: E402

register_tool_routes(v1_router)

v1_router.include_router(
    health.router,
    prefix="/health",
    tags=["health"],
    dependencies=[Depends(get_non_api_token_user)]
)

# Dev Routes
v1_router.include_router(
    dev.router,
    prefix="/dev",
    tags=["dev"],
    dependencies=[Depends(isDevModeEnabledOrRaise), Depends(get_non_api_token_user)],
)

v1_router.include_router(
    utils_router,
    prefix="/utils",
    tags=["utils"],
    dependencies=[Depends(require_authenticated_user)]
)

# Video Streaming Routes
v1_router.include_router(
    stream.router,
    prefix="/stream",
    tags=["stream"],
    dependencies=[Depends(get_non_api_token_user)]
)
