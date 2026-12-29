"""
Admin API Router: headless access to LearnHouse via API tokens.

All endpoints are scoped by org_slug and require API token authentication
(Bearer lh_...). The token's organization must match the org_slug in the URL.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlmodel.ext.asyncio.session import AsyncSession
from src.core.events.database import get_db_session
from src.db.trails import TrailRead
from src.db.users import OrgMemberUserRead, UserRead
from src.security.auth import get_current_user
from src.services.admin.admin import (
    issue_embed_session,
    _require_api_token,
    _resolve_org_slug,
    add_course_to_usergroup,
    add_usergroup_member,
    anonymize_user,
    award_certificate,
    bulk_enroll_users,
    bulk_unenroll_users,
    change_user_role,
    check_course_access,
    complete_activity,
    complete_course,
    create_usergroup,
    delete_usergroup,
    enroll_user,
    export_user_data,
    get_all_user_progress,
    get_course_analytics,
    get_user_by_email,
    get_user_certificates,
    get_user_enrollments,
    get_user_groups,
    get_user_progress,
    get_user_trail_detail,
    issue_magic_link,
    issue_user_token,
    list_course_enrollments,
    list_usergroup_members,
    magic_link_landing_url_for_token,
    provision_user,
    remove_course_from_usergroup,
    remove_usergroup_member,
    remove_user_from_org_admin,
    reset_user_progress,
    revoke_certificate,
    uncomplete_activity,
    unenroll_user,
    update_user_profile,
)


# Every route takes an lh_ API token for this org. Documented once here so
# each operation lists the statuses it shares with the rest.
router = APIRouter(
    responses={
        401: {"description": "No credentials, or an invalid, expired or revoked API token"},
        403: {
            "description": (
                "Not an API token (user sessions are refused), the token's org does "
                "not match org_slug, the org's plan lacks the Admin API, or the token "
                "lacks the right this endpoint needs"
            )
        },
    }
)


# ── Response models for OpenAPI documentation ────────────────────────────────


class TokenResponse(BaseModel):
    """JWT token issued on behalf of a user."""
    access_token: str = Field(description="JWT access token")
    token_type: str = Field(default="bearer", description="Token type (always 'bearer')")
    user_id: int = Field(description="ID of the user the token was issued for")
    user_uuid: str = Field(description="UUID of the user")


class EmbedSessionRequest(BaseModel):
    """Request body for minting an embed session."""
    user_id: int = Field(description="ID of the learner the session is for")
    ttl_seconds: Optional[int] = Field(
        default=None,
        description="Lifetime in seconds, 60 to 3600. Defaults to 900 (15 minutes).",
    )


class EmbedSessionResponse(BaseModel):
    """A short-lived learner session for the embed components."""
    access_token: str = Field(description="Embed session token. Hand it to the browser; never the API token.")
    token_type: str = Field(default="bearer", description="Token type (always 'bearer')")
    expires_in: int = Field(description="Seconds until the session expires")
    expires_at: int = Field(description="Unix time (seconds) the session expires at")
    user_id: int = Field(description="ID of the learner")
    user_uuid: str = Field(description="UUID of the learner")
    org_id: int = Field(description="ID of the organization the session is held to")


class CourseAccessResponse(BaseModel):
    """Whether a user can access a course."""
    has_access: bool = Field(description="True if the user can access the course (public or enrolled)")
    is_enrolled: bool = Field(description="True if the user is enrolled in the course")
    is_public: bool = Field(description="True if the course is public")
    is_published: bool = Field(description="True if the course is published")


class ProgressResponse(BaseModel):
    """User's progress in a specific course."""
    course_uuid: str
    user_id: int
    total_activities: int = Field(description="Total number of activities in the course")
    completed_activities: int = Field(description="Number of activities the user has completed")
    completion_percentage: float = Field(description="Completion percentage (0-100)")
    completed_activity_ids: List[int] = Field(description="IDs of completed activities")


class ProgressSummaryItem(BaseModel):
    """Progress summary for a single course enrollment."""
    course_uuid: str
    course_name: str
    status: str = Field(description="Enrollment status (STATUS_IN_PROGRESS, STATUS_COMPLETED, etc.)")
    total_activities: int
    completed_activities: int
    completion_percentage: float
    enrolled_at: str


class ActivityCompletionResponse(BaseModel):
    """Result of marking an activity as completed."""
    activity_uuid: str
    user_id: int
    completed: bool
    is_new_completion: bool = Field(description="True if this was a new completion (not already completed)")
    course_completed: bool = Field(description="True if this completion finished the entire course")


class ActivityUncompletionResponse(BaseModel):
    """Result of removing an activity completion."""
    activity_uuid: str
    user_id: int
    completed: bool = Field(default=False)


class CourseCompletionResponse(BaseModel):
    """Result of marking an entire course as completed."""
    course_uuid: str
    user_id: int
    completed_count: int = Field(description="Number of newly completed activities")
    already_completed_count: int = Field(description="Number of activities that were already completed")
    total_activities: int
    course_completed: bool
    certificate_awarded: bool = Field(description="True if a certificate was awarded as a result")


class UnenrollResponse(BaseModel):
    detail: str


class CertificateCourseInfo(BaseModel):
    id: Optional[int] = None
    course_uuid: str
    name: str
    description: Optional[str] = None
    thumbnail_image: Optional[str] = None


class CertificateItem(BaseModel):
    """A user's certificate with certification and course info."""
    certificate_user: dict
    certification: dict
    course: CertificateCourseInfo


class IssueTokenRequest(BaseModel):
    """Request body for issuing a user token."""
    user_id: int = Field(description="ID of the user to issue a token for")


class ProvisionUserRequest(BaseModel):
    """Request body for provisioning a new user."""
    email: EmailStr = Field(max_length=320)
    username: str = Field(min_length=1, max_length=150)
    first_name: str = Field(default="", max_length=150)
    last_name: str = Field(default="", max_length=150)
    password: Optional[str] = Field(default=None, max_length=256, description="Optional; if omitted, treated as SSO user with empty password")
    role_id: int = Field(default=4, ge=1, description="Role id for the org membership (default 4 = student)")
    extra_metadata: Optional[dict] = Field(default=None, description="Optional arbitrary JSON metadata attached to the user for headless integrations. Keys that match the organization's signup fields are also saved as the user's answers to them")


class RemoveUserResponse(BaseModel):
    detail: str


class MagicLinkRequest(BaseModel):
    """Request body for issuing a magic sign-in link."""
    user_id: int
    redirect_to: Optional[str] = Field(default=None, description="Same-origin path to open once the user is signed in")
    ttl_seconds: int = Field(default=300, ge=60, le=900, description="Token lifetime in seconds (60–900)")
    host: Optional[str] = Field(
        default=None,
        max_length=253,
        description=(
            "One of the organization's verified custom domains to build the link on, "
            "e.g. a domain served through a CDN. The link goes to that host as given, "
            "so only name a domain the organization still controls. Defaults to the "
            "organization's own site."
        ),
    )


class MagicLinkResponse(BaseModel):
    url: str = Field(description="Clickable URL to deliver to the user")
    token: str = Field(description="Raw JWT, for integrations that build their own URL: `https://{org site}/auth/magic?token={token}`")
    expires_at: str = Field(description="ISO8601 timestamp when the token expires")


class BulkEnrollRequest(BaseModel):
    """Request body for bulk enrolling users into a course."""
    course_uuid: str
    user_ids: List[int] = Field(max_length=500, description="List of user ids to enroll (max 500)")


class BulkEnrollResponse(BaseModel):
    enrolled: List[int] = Field(description="User ids that were newly enrolled")
    already_enrolled: List[int] = Field(description="User ids that already had an enrollment")
    skipped: List[int] = Field(description="User ids that were not members of the org")


class CourseEnrollmentItem(BaseModel):
    """A single row in a course enrollment listing."""
    user: Dict[str, Any]
    enrolled_at: str
    status: str


class ResetProgressResponse(BaseModel):
    course_uuid: str
    user_id: int
    steps_deleted: int


class AwardCertificateResponse(BaseModel):
    user_certification_uuid: str
    user_id: int
    course_uuid: str


class RevokeCertificateResponse(BaseModel):
    detail: str
    user_certification_uuid: str


class UserGroupMemberResponse(BaseModel):
    detail: str
    usergroup_uuid: str
    user_id: int
    # add: "added" (new member) or "source_added" (already in through rules
    # or a sub-group, now also by hand). remove: "removed", "kept" (rules or a
    # sub-group still hold them; see ``sources``) or "absent" (nothing to do).
    status: Optional[str] = None
    sources: Optional[List[str]] = None


class UpdateUserRequest(BaseModel):
    """Fields that can be updated via the admin profile PATCH."""
    # Same bounds as provisioning: an empty username broke the account.
    username: Optional[str] = Field(default=None, min_length=1, max_length=150)
    first_name: Optional[str] = Field(default=None, max_length=150)
    last_name: Optional[str] = Field(default=None, max_length=150)
    email: Optional[EmailStr] = Field(default=None, max_length=320)
    avatar_image: Optional[str] = None
    bio: Optional[str] = None
    details: Optional[Dict[str, Any]] = None
    profile: Optional[Dict[str, Any]] = None


class ChangeRoleRequest(BaseModel):
    role_id: int = Field(description="Target role id")


class ChangeRoleResponse(BaseModel):
    user_id: int
    role_id: int


class CreateUserGroupRequest(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""


class DeleteUserGroupResponse(BaseModel):
    detail: str
    usergroup_uuid: str


class UserGroupMemberListItem(BaseModel):
    user: Dict[str, Any]
    added_at: str


class UserUserGroupItem(BaseModel):
    usergroup: Dict[str, Any]
    added_at: str


class UserGroupCourseResponse(BaseModel):
    detail: str
    usergroup_uuid: str
    course_uuid: str


class BulkUnenrollRequest(BaseModel):
    course_uuid: str
    user_ids: List[int] = Field(max_length=500)


class BulkUnenrollResponse(BaseModel):
    unenrolled: List[int]
    not_enrolled: List[int]


class AnonymizeUserResponse(BaseModel):
    detail: str
    user_id: int
    anonymized_email: str
    api_tokens_revoked: int


class CourseAnalyticsResponse(BaseModel):
    course_uuid: str
    enrollment_count: int
    completed_count: int
    in_progress_count: int
    total_activities: int
    average_completion_percentage: float
    certificate_count: int


class UserGroupResponse(BaseModel):
    """A user group / cohort."""
    id: int
    org_id: int
    usergroup_uuid: str
    name: str
    description: str
    creation_date: str
    update_date: str


class UserDataExportResponse(BaseModel):
    """Full GDPR data export bundle."""
    profile: Dict[str, Any] = Field(description="The user's profile (scrubbed of sensitive fields)")
    memberships: List[Dict[str, Any]] = Field(description="Org memberships scoped to the caller's org")
    trails: List[Dict[str, Any]] = Field(description="Learning trails in the caller's org")
    trail_runs: List[Dict[str, Any]] = Field(description="Course enrollments / trail runs")
    trail_steps: List[Dict[str, Any]] = Field(description="Activity completions")
    certificates: List[Dict[str, Any]] = Field(description="Certificates awarded in the caller's org")
    user_groups: List[Dict[str, Any]] = Field(description="Cohort memberships in the caller's org")
    exported_at: str = Field(description="ISO8601 timestamp when the export was generated")


class TrailActivityProgress(BaseModel):
    """A single activity within a chapter, annotated with the user's completion state."""
    activity_uuid: str
    activity_id: int
    name: str
    activity_type: str
    activity_sub_type: str
    order: int = Field(description="Order of this activity within its chapter")
    published: bool
    completed: bool
    teacher_verified: bool = Field(default=False, description="Whether a teacher has verified the completion (assignments)")
    grade: str = Field(default="", description="Grade/feedback recorded on the trail step, when set")
    completed_at: Optional[str] = Field(default=None, description="ISO timestamp when the activity was marked complete; null if not completed")


class TrailChapterProgress(BaseModel):
    """A chapter inside a course with its activities and per-chapter counts."""
    chapter_uuid: str
    chapter_id: int
    name: str
    order: int
    total_activities: int
    completed_activities: int
    activities: List[TrailActivityProgress]


class TrailCourseProgress(BaseModel):
    """A course the user is enrolled in (or has touched), with the full chapter/activity breakdown."""
    course_uuid: str
    course_id: int
    course_name: str
    status: Optional[str] = Field(default=None, description="TrailRun status (STATUS_IN_PROGRESS, STATUS_COMPLETED, …); null when there is no enrollment row")
    enrolled_at: Optional[str] = Field(default=None, description="ISO timestamp the user was enrolled; null when there is no enrollment row")
    total_activities: int
    completed_activities: int
    completion_percentage: float
    chapters: List[TrailChapterProgress]


class UserTrailDetail(BaseModel):
    """Full breakdown of a user's trail across courses in the org."""
    trail_uuid: Optional[str] = Field(default=None, description="Null if the user has never started a trail in this org")
    user_id: int
    org_id: int
    creation_date: Optional[str] = None
    update_date: Optional[str] = None
    courses: List[TrailCourseProgress]


# ── Auth endpoints ───────────────────────────────────────────────────────────


@router.post(
    "/{org_slug}/auth/token",
    response_model=TokenResponse,
    summary="Issue a user token",
    description=(
        "Issue a JWT access token on behalf of a user. The user must belong to "
        "the organization matching the org_slug. Requires `users.action_update` permission. "
        "Privileged targets (org Admin/Maintainer, platform backoffice staff member) are refused."
    ),
    responses={
        200: {"description": "Access token minted on behalf of the target user.", "model": TokenResponse},
        403: {"description": "API token lacks permission, target is privileged, user not in org, or org_slug mismatch"},
        404: {"description": "User or organization not found"},
    },
)
async def api_admin_issue_token(
    org_slug: str,
    body: IssueTokenRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await issue_user_token(token_user, body.user_id, db_session)
    return TokenResponse(**result)


@router.post(
    "/{org_slug}/auth/embed-session",
    response_model=EmbedSessionResponse,
    summary="Mint an embed session",
    description=(
        "Mint a short-lived session for a learner, for the LearnHouse embed components "
        "(@learnhouse/react, @learnhouse/vue) to act as that learner in a browser. "
        "The session lasts 15 minutes by default (1 hour at most) and has no refresh token: "
        "mint a new one when it expires. It only works inside this organization, only on the "
        "routes the embed components use, and never on account settings. "
        "Requires `users.action_update` permission. Privileged targets (org Admin/Maintainer, "
        "platform backoffice staff member) and accounts that belong to other organizations are refused."
    ),
    responses={
        200: {"description": "Embed session minted for the learner.", "model": EmbedSessionResponse},
        403: {"description": "API token lacks permission, target is privileged or shared, user not in org, or org_slug mismatch"},
        404: {"description": "User or organization not found"},
        422: {"description": "ttl_seconds out of range"},
    },
)
async def api_admin_issue_embed_session(
    org_slug: str,
    body: EmbedSessionRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> EmbedSessionResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await issue_embed_session(token_user, body.user_id, db_session, body.ttl_seconds)
    return EmbedSessionResponse(**result)


# ── Course access ────────────────────────────────────────────────────────────


@router.get(
    "/{org_slug}/courses/{course_uuid}/access/{user_id}",
    response_model=CourseAccessResponse,
    summary="Check user course access",
    description=(
        "Check if a user can access a specific course. Returns enrollment status "
        "and whether the course is public. Requires `courses.action_read` permission."
    ),
    responses={
        200: {"description": "Access check result: whether the user can view the course.", "model": CourseAccessResponse},
        404: {"description": "Course not found"},
    },
)
async def api_admin_check_course_access(
    org_slug: str,
    course_uuid: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> CourseAccessResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await check_course_access(token_user, course_uuid, user_id, db_session)
    return CourseAccessResponse(**result)


# ── Enrollment endpoints ─────────────────────────────────────────────────────


# NOTE: /enrollments/bulk/unenroll must be declared BEFORE the generic
# /enrollments/{user_id}/{course_uuid} route below. FastAPI matches routes in
# declaration order, and "bulk" would fail int coercion on user_id → 422.
@router.post(
    "/{org_slug}/enrollments/bulk/unenroll",
    response_model=BulkUnenrollResponse,
    summary="Bulk unenroll users from a course",
    description=(
        "Mirror of bulk enroll. Users not currently enrolled are reported in `not_enrolled`. "
        "Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "Per-user unenroll summary: unenrolled, not_enrolled.", "model": BulkUnenrollResponse},
        404: {"description": "Course not found"},
    },
)
async def api_admin_bulk_unenroll(
    org_slug: str,
    body: BulkUnenrollRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> BulkUnenrollResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await bulk_unenroll_users(
        token_user=token_user,
        course_uuid=body.course_uuid,
        user_ids=body.user_ids,
        db_session=db_session,
    )
    return BulkUnenrollResponse(**result)


@router.post(
    "/{org_slug}/enrollments/{user_id}/{course_uuid}",
    response_model=TrailRead,
    summary="Enroll user in course",
    description=(
        "Enroll a user in a course on their behalf. Creates the learning trail "
        "and trail run. The user must belong to the organization. "
        "Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "User enrolled; returns the user's updated trail with all runs.", "model": TrailRead},
        400: {"description": "User is already enrolled"},
        404: {"description": "User or course not found"},
    },
)
async def api_admin_enroll_user(
    request: Request,
    org_slug: str,
    user_id: int,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> TrailRead:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    return await enroll_user(request, token_user, user_id, course_uuid, db_session)


@router.delete(
    "/{org_slug}/enrollments/{user_id}/{course_uuid}",
    response_model=UnenrollResponse,
    summary="Unenroll user from course",
    description=(
        "Unenroll a user from a course. Removes the enrollment and all associated "
        "progress (trail steps). Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "User unenrolled; trail steps for this course are deleted.", "model": UnenrollResponse},
        404: {"description": "Enrollment not found"},
    },
)
async def api_admin_unenroll_user(
    org_slug: str,
    user_id: int,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UnenrollResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await unenroll_user(token_user, user_id, course_uuid, db_session)
    return UnenrollResponse(**result)


@router.get(
    "/{org_slug}/enrollments/{user_id}",
    response_model=TrailRead,
    summary="Get user enrollments",
    description=(
        "Get all course enrollments for a user in the organization, "
        "including trail runs and steps. Requires `courses.action_read` permission."
    ),
    responses={
        200: {"description": "The user's trail with every course enrollment and step.", "model": TrailRead},
        404: {"description": "User not found or not a member of this organization"},
    },
)
async def api_admin_get_user_enrollments(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> TrailRead:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    return await get_user_enrollments(token_user, user_id, db_session)


# ── Progress endpoints ───────────────────────────────────────────────────────


@router.get(
    "/{org_slug}/progress/{user_id}/{course_uuid}",
    response_model=ProgressResponse,
    summary="Get user progress in course",
    description=(
        "Get a user's progress in a specific course including completion percentage "
        "and list of completed activity IDs. Requires `courses.action_read` permission."
    ),
    responses={
        200: {"description": "Progress summary (completion percentage + completed activity ids).", "model": ProgressResponse},
        404: {"description": "Course not found"},
    },
)
async def api_admin_get_user_progress(
    org_slug: str,
    user_id: int,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ProgressResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await get_user_progress(token_user, user_id, course_uuid, db_session)
    return ProgressResponse(**result)


@router.post(
    "/{org_slug}/progress/{user_id}/activities/{activity_uuid}/complete",
    response_model=ActivityCompletionResponse,
    summary="Mark activity as completed",
    description=(
        "Mark an activity as completed on behalf of a user. Automatically creates "
        "enrollment if needed. If this completes the entire course, a certificate "
        "is awarded (if configured). Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "Activity marked complete; includes whether this completed the course.", "model": ActivityCompletionResponse},
        404: {"description": "Activity not found"},
    },
)
async def api_admin_complete_activity(
    request: Request,
    org_slug: str,
    user_id: int,
    activity_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ActivityCompletionResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await complete_activity(request, token_user, user_id, activity_uuid, db_session)
    return ActivityCompletionResponse(**result)


@router.delete(
    "/{org_slug}/progress/{user_id}/activities/{activity_uuid}/complete",
    response_model=ActivityUncompletionResponse,
    summary="Undo activity completion",
    description=(
        "Remove a user's activity completion. Does not revoke certificates. "
        "Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "Activity completion removed.", "model": ActivityUncompletionResponse},
        404: {"description": "Activity not found"},
    },
)
async def api_admin_uncomplete_activity(
    org_slug: str,
    user_id: int,
    activity_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ActivityUncompletionResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await uncomplete_activity(token_user, user_id, activity_uuid, db_session)
    return ActivityUncompletionResponse(**result)


@router.post(
    "/{org_slug}/progress/{user_id}/{course_uuid}/complete",
    response_model=CourseCompletionResponse,
    summary="Mark entire course as completed",
    description=(
        "Mark all activities in a course as completed for a user. Skips activities "
        "that are already completed. Awards a certificate if configured. "
        "Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "All activities marked complete; indicates whether a certificate was awarded.", "model": CourseCompletionResponse},
        404: {"description": "Course not found"},
    },
)
async def api_admin_complete_course(
    request: Request,
    org_slug: str,
    user_id: int,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> CourseCompletionResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await complete_course(request, token_user, user_id, course_uuid, db_session)
    return CourseCompletionResponse(**result)


@router.get(
    "/{org_slug}/progress/{user_id}",
    response_model=List[ProgressSummaryItem],
    summary="Get all user progress",
    description=(
        "Get a progress summary across all courses a user is enrolled in. "
        "Returns completion percentage and status for each enrollment. "
        "Requires `courses.action_read` permission."
    ),
    responses={
        200: {"description": "One row per course enrollment with completion percentage and status."},
        404: {"description": "User not found or not a member of this organization"},
    },
)
async def api_admin_get_all_user_progress(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> List[ProgressSummaryItem]:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    results = await get_all_user_progress(token_user, user_id, db_session)
    return [ProgressSummaryItem(**r) for r in results]


# ── Trail breakdown endpoints (read-only) ────────────────────────────────────


@router.get(
    "/{org_slug}/trails/{user_id}",
    response_model=UserTrailDetail,
    summary="Get user trail with full progress breakdown",
    description=(
        "Return the user's trail in the organization with a full chapter-by-chapter "
        "and activity-by-activity progress breakdown for every course they are "
        "enrolled in. Each activity carries its completion state, teacher "
        "verification flag, grade, and completion timestamp. Requires "
        "`courses.action_read` permission."
    ),
    responses={
        200: {"description": "Full trail breakdown grouped by course → chapter → activity.", "model": UserTrailDetail},
        403: {"description": "API token lacks access to this organization"},
        404: {"description": "User not found or not a member of this organization"},
    },
)
async def api_admin_get_user_trail_detail(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserTrailDetail:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await get_user_trail_detail(token_user, user_id, db_session)
    return UserTrailDetail(**result)


@router.get(
    "/{org_slug}/trails/{user_id}/courses/{course_uuid}",
    response_model=UserTrailDetail,
    summary="Get user trail breakdown for a single course",
    description=(
        "Return the user's full chapter-by-chapter and activity-by-activity "
        "progress breakdown for a single course. Surfaces progress even when the "
        "user has no explicit enrollment row (status will be null in that case). "
        "Requires `courses.action_read` permission."
    ),
    responses={
        200: {"description": "Full breakdown for the requested course only.", "model": UserTrailDetail},
        403: {"description": "API token lacks access to this organization"},
        404: {"description": "Course or user not found"},
    },
)
async def api_admin_get_user_course_trail_detail(
    org_slug: str,
    user_id: int,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserTrailDetail:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await get_user_trail_detail(
        token_user, user_id, db_session, course_uuid=course_uuid
    )
    return UserTrailDetail(**result)


# ── Certification endpoints (read-only) ──────────────────────────────────────


@router.get(
    "/{org_slug}/certifications/{user_id}",
    response_model=List[CertificateItem],
    summary="Get user certificates",
    description=(
        "Get all certificates awarded to a user in the organization. "
        "Includes certification details and course information. "
        "Requires `certifications.action_read` permission."
    ),
    responses={
        200: {"description": "All certificates awarded to the user in this org."},
        404: {"description": "User not found or not a member of this organization"},
    },
)
async def api_admin_get_user_certificates(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> List[CertificateItem]:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    results = await get_user_certificates(token_user, user_id, db_session)
    return [CertificateItem(**r) for r in results]


# ── User provisioning ────────────────────────────────────────────────────────


@router.post(
    "/{org_slug}/users",
    response_model=UserRead,
    summary="Provision a user",
    description=(
        "Create a user and attach them to the organization in one call. Designed "
        "for SSO/JIT provisioning: the user's email is auto-verified and the "
        "normal email-verification flow is skipped. If a user with the given "
        "email already exists in another organization, they are attached to this "
        "org (idempotent); the password/username/name fields in the request are "
        "ignored in that case. "
        "Requires `users.action_create` permission."
    ),
    responses={
        200: {"description": "User created or attached to the org. Returns the user.", "model": UserRead},
        400: {"description": "Email already in this org, duplicate username, weak password, or invalid role_id"},
        403: {"description": "Member limit reached, feature disabled, role belongs to another org, role is elevated (Admin/Maintainer), or token creator lacks privilege"},
        429: {"description": "Too many provisioning requests for this token"},
    },
)
async def api_admin_provision_user(
    request: Request,
    org_slug: str,
    body: ProvisionUserRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserRead:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)

    from src.services.security.rate_limiting import check_admin_user_provision_rate_limit
    is_allowed, retry_after = check_admin_user_provision_rate_limit(token_user.id)
    if not is_allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many user provisioning requests. Please slow down.",
            headers={"Retry-After": str(retry_after)},
        )

    return await provision_user(
        token_user=token_user,
        email=body.email,
        username=body.username,
        first_name=body.first_name,
        last_name=body.last_name,
        password=body.password,
        role_id=body.role_id,
        request=request,
        db_session=db_session,
        extra_metadata=body.extra_metadata,
    )


@router.delete(
    "/{org_slug}/users/{user_id}",
    response_model=RemoveUserResponse,
    summary="Remove a user from the organization",
    description=(
        "Remove a user's organization membership. The user account itself is "
        "preserved (it may belong to other orgs). Blocks removing the last admin. "
        "Requires `users.action_delete` permission."
    ),
    responses={
        200: {"description": "Membership removed. The user account is preserved.", "model": RemoveUserResponse},
        400: {"description": "User is the last admin"},
        404: {"description": "User not in org"},
    },
)
async def api_admin_remove_user(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> RemoveUserResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await remove_user_from_org_admin(token_user, user_id, db_session)
    return RemoveUserResponse(**result)


@router.get(
    "/{org_slug}/users/by-email/{email}",
    response_model=OrgMemberUserRead,
    summary="Look up a user by email",
    description=(
        "Find a user by email within the organization. Returns 404 if the user "
        "does not exist or is not a member of this org. "
        "Requires `users.action_read` permission."
    ),
    responses={
        200: {"description": "The user matching the given email within this org.", "model": OrgMemberUserRead},
        404: {"description": "User not found in this organization"},
    },
)
async def api_admin_get_user_by_email(
    org_slug: str,
    email: str = Path(description="URL-encoded email address"),
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> OrgMemberUserRead:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)

    # Throttle per-token: 200/404 distinguishes "in org" vs "not in org",
    # which is useful to integrators but also a bulk-enumeration oracle if
    # a token is leaked.
    from src.services.security.rate_limiting import check_admin_user_lookup_rate_limit
    is_allowed, retry_after = check_admin_user_lookup_rate_limit(token_user.id)
    if not is_allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many user lookups. Please slow down.",
            headers={"Retry-After": str(retry_after)},
        )

    return await get_user_by_email(token_user, email, db_session)


# ── Magic link ───────────────────────────────────────────────────────────────


@router.post(
    "/{org_slug}/auth/magic-link",
    response_model=MagicLinkResponse,
    summary="Issue a magic sign-in link",
    description=(
        "Generate a short-lived URL that, when opened in a browser, will log "
        "the target user in and optionally redirect them to a specific path. "
        "Token lifetime is clamped to 60–900 seconds.\n\n"
        "The URL is on the organization's own site (its verified custom domain, "
        "else its LearnHouse subdomain). Each link signs in once: any later use "
        "is refused. A user with two-factor authentication enabled is still "
        "asked for their code.\n\n"
        "The target must be an ordinary member. Consuming the link mints a full "
        "session, so the same rule as `/users/{user_id}/token` applies: an API "
        "token cannot sign in as an organization Admin or Maintainer, or as a "
        "platform backoffice staff member. "
        "Requires `users.action_update` permission."
    ),
    responses={
        200: {"description": "Magic sign-in URL and underlying JWT. Token lifetime is already clamped.", "model": MagicLinkResponse},
        400: {"description": "redirect_to is not a same-origin path, or host is not a verified custom domain of the organization"},
        403: {
            "description": (
                "User not in this org, or the target is an Admin, Maintainer or "
                "backoffice; distinguish by the detail message before treating "
                "it as a membership problem"
            )
        },
        404: {"description": "User not found"},
    },
)
async def api_admin_issue_magic_link(
    request: Request,
    org_slug: str,
    body: MagicLinkRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> MagicLinkResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await issue_magic_link(
        token_user=token_user,
        user_id=body.user_id,
        redirect_to=body.redirect_to,
        ttl_seconds=body.ttl_seconds,
        org_slug=org_slug,
        request=request,
        db_session=db_session,
        host=body.host,
    )
    return MagicLinkResponse(**result)


@router.get(
    "/{org_slug}/auth/magic-consume",
    summary="Open a magic sign-in link issued by an older version (browser-facing)",
    description=(
        "Public endpoint (no API token required). Links are now issued straight "
        "to the org's sign-in page (`/auth/magic`), which redeems them. This "
        "endpoint keeps links in the older API form working: it forwards the "
        "browser to that page on the org's own domain without spending the link."
    ),
    responses={
        302: {"description": "Forward to the org's sign-in page, which redeems the link"},
    },
)
async def api_admin_magic_consume(
    request: Request,
    org_slug: str,
    token: str = Query(..., description="Magic-link JWT"),
    db_session: AsyncSession = Depends(get_db_session),
):
    target = await magic_link_landing_url_for_token(
        token=token, org_slug=org_slug, request=request, db_session=db_session
    )
    return RedirectResponse(url=target, status_code=302)


# ── Bulk enrollment ──────────────────────────────────────────────────────────


@router.post(
    "/{org_slug}/enrollments/bulk",
    response_model=BulkEnrollResponse,
    summary="Bulk enroll users in a course",
    description=(
        "Enroll a batch of users into a single course. Users who are already "
        "enrolled are reported in `already_enrolled`. Users who are not members "
        "of the org are reported in `skipped`. "
        "Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "Per-user enrollment summary: enrolled, already_enrolled, skipped.", "model": BulkEnrollResponse},
        404: {"description": "Course not found"},
    },
)
async def api_admin_bulk_enroll(
    request: Request,
    org_slug: str,
    body: BulkEnrollRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> BulkEnrollResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await bulk_enroll_users(
        token_user=token_user,
        course_uuid=body.course_uuid,
        user_ids=body.user_ids,
        request=request,
        db_session=db_session,
    )
    return BulkEnrollResponse(**result)


@router.get(
    "/{org_slug}/courses/{course_uuid}/enrollments",
    response_model=List[CourseEnrollmentItem],
    summary="List users enrolled in a course",
    description=(
        "Reverse lookup: get all users currently enrolled in a course, with "
        "pagination. Returns enrollment status and enrolled_at per user. "
        "Requires `courses.action_read` permission."
    ),
    responses={
        200: {"description": "One row per enrolled user in this course, with status and enrolled_at."},
        404: {"description": "Course not found"},
    },
)
async def api_admin_list_course_enrollments(
    org_slug: str,
    course_uuid: str,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> List[CourseEnrollmentItem]:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    results = await list_course_enrollments(
        token_user, course_uuid, db_session, page=page, limit=limit
    )
    return [CourseEnrollmentItem(**r) for r in results]


# ── Progress reset ───────────────────────────────────────────────────────────


@router.post(
    "/{org_slug}/progress/{user_id}/{course_uuid}/reset",
    response_model=ResetProgressResponse,
    summary="Reset a user's progress in a course",
    description=(
        "Delete all of a user's trail steps for a course, keeping the "
        "enrollment intact. The user can retake the course from scratch. "
        "Requires `courses.action_update` permission."
    ),
    responses={
        200: {"description": "Returns the number of trail steps deleted for this user/course.", "model": ResetProgressResponse},
        404: {"description": "User or course not found"},
    },
)
async def api_admin_reset_user_progress(
    org_slug: str,
    user_id: int,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ResetProgressResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await reset_user_progress(token_user, user_id, course_uuid, db_session)
    return ResetProgressResponse(**result)


# ── Certificate award / revoke ───────────────────────────────────────────────


@router.post(
    "/{org_slug}/certifications/{user_id}/{course_uuid}/award",
    response_model=AwardCertificateResponse,
    summary="Manually award a certificate",
    description=(
        "Award a certificate to a user bypassing the normal completion gate. "
        "Useful for migrations and manual overrides. The course must have a "
        "certification configured. "
        "Requires `certifications.action_create` permission."
    ),
    responses={
        200: {"description": "Certificate awarded; returns the new user_certification_uuid.", "model": AwardCertificateResponse},
        400: {"description": "User already has a certificate for this course"},
        404: {"description": "Course or certification not found"},
    },
)
async def api_admin_award_certificate(
    request: Request,
    org_slug: str,
    user_id: int,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> AwardCertificateResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await award_certificate(
        token_user, user_id, course_uuid, request, db_session
    )
    return AwardCertificateResponse(**result)


@router.delete(
    "/{org_slug}/certifications/{user_id}/{user_certification_uuid}",
    response_model=RevokeCertificateResponse,
    summary="Revoke a user's certificate",
    description=(
        "Delete a certificate row. Does not affect course enrollment or progress. "
        "Requires `certifications.action_delete` permission."
    ),
    responses={
        200: {"description": "Certificate revoked. The cert row is hard-deleted.", "model": RevokeCertificateResponse},
        404: {"description": "Certificate not found"},
    },
)
async def api_admin_revoke_certificate(
    org_slug: str,
    user_id: int,
    user_certification_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> RevokeCertificateResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await revoke_certificate(
        token_user, user_id, user_certification_uuid, db_session
    )
    return RevokeCertificateResponse(**result)


# ── User group membership ────────────────────────────────────────────────────


@router.post(
    "/{org_slug}/usergroups/{usergroup_uuid}/members/{user_id}",
    response_model=UserGroupMemberResponse,
    summary="Add a user to a user group",
    description=(
        "Add a user to a cohort/group. Both must belong to the token's org. "
        "Requires `usergroups.action_update` permission."
    ),
    responses={
        200: {"description": "User added to the cohort.", "model": UserGroupMemberResponse},
        400: {"description": "User is already in this group"},
        404: {"description": "User or group not found"},
    },
)
async def api_admin_add_usergroup_member(
    org_slug: str,
    usergroup_uuid: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserGroupMemberResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await add_usergroup_member(
        token_user, usergroup_uuid, user_id, db_session
    )
    return UserGroupMemberResponse(**result)


@router.delete(
    "/{org_slug}/usergroups/{usergroup_uuid}/members/{user_id}",
    response_model=UserGroupMemberResponse,
    summary="Remove a user from a user group",
    description=(
        "Remove a user's direct membership of a cohort/group. The user account itself is preserved. "
        "Idempotent: `status` is `removed`, `kept` (the group's rules or a sub-group still "
        "include them) or `absent` (they were not a member). "
        "Requires `usergroups.action_update` permission."
    ),
    responses={
        200: {"description": "Removal applied (see `status`).", "model": UserGroupMemberResponse},
        404: {"description": "User or group not found"},
    },
)
async def api_admin_remove_usergroup_member(
    org_slug: str,
    usergroup_uuid: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserGroupMemberResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await remove_usergroup_member(
        token_user, usergroup_uuid, user_id, db_session
    )
    return UserGroupMemberResponse(**result)


# ── User profile and role updates ────────────────────────────────────────────


@router.patch(
    "/{org_slug}/users/{user_id}",
    response_model=OrgMemberUserRead,
    summary="Update a user's profile",
    description=(
        "Update profile fields of an org member. Supports partial updates: "
        "only fields present in the request body are changed. Duplicate "
        "email/username is rejected. "
        "Requires `users.action_update` permission."
    ),
    responses={
        200: {"description": "Updated user profile.", "model": OrgMemberUserRead},
        400: {"description": "Duplicate email or username"},
        404: {"description": "User not in org"},
    },
)
async def api_admin_update_user_profile(
    org_slug: str,
    user_id: int,
    body: UpdateUserRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> OrgMemberUserRead:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    updates = body.model_dump(exclude_unset=True)
    return await update_user_profile(token_user, user_id, updates, db_session)


@router.patch(
    "/{org_slug}/users/{user_id}/role",
    response_model=ChangeRoleResponse,
    summary="Change a user's org role",
    description=(
        "Change the user's role within the organization. Blocks demoting the "
        "last admin. The target role must belong to this org or be a global role. "
        "Requires `users.action_update` and `roles.action_update` permissions."
    ),
    responses={
        200: {"description": "User role updated.", "model": ChangeRoleResponse},
        400: {"description": "Cannot demote the last admin"},
        403: {"description": "Role does not belong to this organization"},
        404: {"description": "User or role not found"},
    },
)
async def api_admin_change_user_role(
    org_slug: str,
    user_id: int,
    body: ChangeRoleRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> ChangeRoleResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await change_user_role(token_user, user_id, body.role_id, db_session)
    return ChangeRoleResponse(**result)


# ── User group CRUD ──────────────────────────────────────────────────────────


@router.post(
    "/{org_slug}/usergroups",
    response_model=UserGroupResponse,
    summary="Create a user group",
    description=(
        "Create a cohort/user group owned by the organization. "
        "Requires `usergroups.action_create` permission."
    ),
    responses={
        200: {"description": "The newly created cohort.", "model": UserGroupResponse},
    },
)
async def api_admin_create_usergroup(
    org_slug: str,
    body: CreateUserGroupRequest,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserGroupResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    group = await create_usergroup(token_user, body.name, body.description, db_session)
    return UserGroupResponse(**group.model_dump())


@router.delete(
    "/{org_slug}/usergroups/{usergroup_uuid}",
    response_model=DeleteUserGroupResponse,
    summary="Delete a user group",
    description=(
        "Delete a user group and all its memberships and course links. "
        "The underlying users and courses are untouched. "
        "Requires `usergroups.action_delete` permission."
    ),
    responses={
        200: {"description": "Cohort and all its memberships/course links deleted.", "model": DeleteUserGroupResponse},
        404: {"description": "UserGroup not found"},
    },
)
async def api_admin_delete_usergroup(
    org_slug: str,
    usergroup_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> DeleteUserGroupResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await delete_usergroup(token_user, usergroup_uuid, db_session)
    return DeleteUserGroupResponse(**result)


@router.get(
    "/{org_slug}/usergroups/{usergroup_uuid}/members",
    response_model=List[UserGroupMemberListItem],
    summary="List members of a user group",
    description=(
        "Reverse lookup: list users belonging to a cohort, with pagination. "
        "Requires `usergroups.action_read` permission."
    ),
    responses={
        200: {"description": "Members of the cohort, paginated."},
        404: {"description": "UserGroup not found"},
    },
)
async def api_admin_list_usergroup_members(
    org_slug: str,
    usergroup_uuid: str,
    page: int = Query(1, ge=1),
    limit: int = Query(25, ge=1, le=100),
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> List[UserGroupMemberListItem]:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    results = await list_usergroup_members(
        token_user, usergroup_uuid, db_session, page=page, limit=limit
    )
    return [UserGroupMemberListItem(**r) for r in results]


@router.get(
    "/{org_slug}/users/{user_id}/groups",
    response_model=List[UserUserGroupItem],
    summary="List user groups a user belongs to",
    description=(
        "Reverse lookup: which cohorts is this user a member of? "
        "Requires `usergroups.action_read` permission."
    ),
    responses={
        200: {"description": "Cohorts the user belongs to within this org."},
        404: {"description": "User not in org"},
    },
)
async def api_admin_get_user_groups(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> List[UserUserGroupItem]:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    results = await get_user_groups(token_user, user_id, db_session)
    return [UserUserGroupItem(**r) for r in results]


# ── Cohort → course access ───────────────────────────────────────────────────


@router.post(
    "/{org_slug}/usergroups/{usergroup_uuid}/courses/{course_uuid}",
    response_model=UserGroupCourseResponse,
    summary="Grant a cohort access to a course",
    description=(
        "Link a course to a user group; all members of the group gain the "
        "access rights configured for that group. "
        "Requires `usergroups.action_update` permission."
    ),
    responses={
        200: {"description": "Course linked to the cohort.", "model": UserGroupCourseResponse},
        400: {"description": "Course already linked to this group"},
        404: {"description": "Group or course not found"},
    },
)
async def api_admin_add_course_to_usergroup(
    org_slug: str,
    usergroup_uuid: str,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserGroupCourseResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await add_course_to_usergroup(
        token_user, usergroup_uuid, course_uuid, db_session
    )
    return UserGroupCourseResponse(**result)


@router.delete(
    "/{org_slug}/usergroups/{usergroup_uuid}/courses/{course_uuid}",
    response_model=UserGroupCourseResponse,
    summary="Revoke a cohort's access to a course",
    description=(
        "Unlink a course from a user group. Members of the cohort lose access unless granted through another path. "
        "Requires `usergroups.action_update` permission."
    ),
    responses={
        200: {"description": "Course unlinked from the cohort.", "model": UserGroupCourseResponse},
        404: {"description": "Group or link not found"},
    },
)
async def api_admin_remove_course_from_usergroup(
    org_slug: str,
    usergroup_uuid: str,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserGroupCourseResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await remove_course_from_usergroup(
        token_user, usergroup_uuid, course_uuid, db_session
    )
    return UserGroupCourseResponse(**result)


# ── GDPR export / anonymize ──────────────────────────────────────────────────


@router.get(
    "/{org_slug}/users/{user_id}/export",
    response_model=UserDataExportResponse,
    summary="Full GDPR data export for a user",
    description=(
        "Return a JSON bundle containing the user's profile, org memberships, "
        "trails, runs, steps, certificates, and cohort memberships. Intended "
        "for GDPR Article 15 (Right of Access) compliance. All sub-collections "
        "are scoped to the caller's org. "
        "Requires `users.action_read` permission."
    ),
    responses={
        200: {"description": "Bundle of all user data scoped to this org.", "model": UserDataExportResponse},
        404: {"description": "User not in org"},
    },
)
async def api_admin_export_user_data(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> UserDataExportResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    bundle = await export_user_data(token_user, user_id, db_session)
    return UserDataExportResponse(**bundle)


@router.post(
    "/{org_slug}/users/{user_id}/anonymize",
    response_model=AnonymizeUserResponse,
    summary="GDPR right-to-be-forgotten",
    description=(
        "Scrub a user's PII (email, name, avatar, bio, details, profile, "
        "password). Delete API tokens the user created. Keeps trails and "
        "certificates so course analytics remain accurate. Invalidates "
        "session cache. "
        "Requires `users.action_delete` permission."
    ),
    responses={
        200: {"description": "User PII scrubbed; reports how many API tokens were revoked.", "model": AnonymizeUserResponse},
        404: {"description": "User not in org"},
    },
)
async def api_admin_anonymize_user(
    org_slug: str,
    user_id: int,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> AnonymizeUserResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await anonymize_user(token_user, user_id, db_session)
    return AnonymizeUserResponse(**result)


# ── Course analytics ─────────────────────────────────────────────────────────


@router.get(
    "/{org_slug}/courses/{course_uuid}/analytics",
    response_model=CourseAnalyticsResponse,
    summary="Aggregate stats for a course",
    description=(
        "Returns enrollment/completion counts, average completion percentage "
        "across all enrollees, and total certificates awarded. "
        "Requires `courses.action_read` permission."
    ),
    responses={
        200: {"description": "Aggregate course stats: enrollment, completion, certificates, etc.", "model": CourseAnalyticsResponse},
        404: {"description": "Course not found"},
    },
)
async def api_admin_get_course_analytics(
    org_slug: str,
    course_uuid: str,
    current_user=Depends(get_current_user),
    db_session: AsyncSession = Depends(get_db_session),
) -> CourseAnalyticsResponse:
    token_user = _require_api_token(current_user)
    await _resolve_org_slug(org_slug, token_user, db_session)
    result = await get_course_analytics(token_user, course_uuid, db_session)
    return CourseAnalyticsResponse(**result)
