"""
Tests for the Admin API service layer.

Tests the headless admin API functions that operate via API token authentication.
Uses an in-memory SQLite database with real SQLModel tables.
"""

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from sqlmodel import select
from fastapi import HTTPException
from starlette.requests import Request

from src.db.users import APITokenUser, User
from src.db.organizations import Organization
from src.db.org_invitations import InvitationStatus, OrgInvitation
from src.db.user_organizations import UserOrganization
from src.db.courses.courses import Course
from src.db.courses.certifications import CertificateUser, Certifications
from src.db.courses.chapters import Chapter
from src.db.courses.activities import Activity, ActivityTypeEnum, ActivitySubTypeEnum
from src.db.courses.chapter_activities import ChapterActivity
from src.db.trails import Trail
from src.db.trail_runs import TrailRun
from src.db.trail_steps import TrailStep
from src.db.api_tokens import APIToken
from src.db.roles import Role, RoleTypeEnum
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroups import UserGroup
from src.db.usergroup_user import UserGroupUser

from src.services.admin.admin import (
    _require_api_token,
    _resolve_org_slug,
    _get_user_in_org,
    add_course_to_usergroup,
    add_usergroup_member,
    anonymize_user,
    award_certificate,
    bulk_enroll_users,
    bulk_unenroll_users,
    change_user_role,
    check_course_access,
    consume_magic_link_token,
    create_usergroup,
    delete_usergroup,
    enroll_user,
    export_user_data,
    get_course_analytics,
    get_user_by_email,
    get_user_enrollments,
    get_user_groups,
    get_user_progress,
    get_user_trail_detail,
    issue_magic_link,
    complete_activity,
    uncomplete_activity,
    complete_course,
    get_all_user_progress,
    get_user_certificates,
    issue_user_token,
    list_course_enrollments,
    list_usergroup_members,
    provision_user,
    remove_course_from_usergroup,
    remove_usergroup_member,
    remove_user_from_org_admin,
    reset_user_progress,
    revoke_certificate,
    unenroll_user,
    update_user_profile,
)


# Admin API endpoints enforce the token's rights buckets; these fixtures exercise
# the endpoints' own logic, so the token holds every bucket they check.
FULL_ADMIN_API_RIGHTS = {
    bucket: {
        "action_create": True,
        "action_read": True,
        "action_update": True,
        "action_delete": True,
    }
    for bucket in ("users", "roles", "courses", "certifications", "usergroups")
}


# ── Fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture
async def org(db):
    org = Organization(
        id=1,
        name="Test Org",
        slug="test-org",
        email="test@org.com",
        org_uuid="org_test123",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


@pytest.fixture
async def other_org(db):
    org = Organization(
        id=2,
        name="Other Org",
        slug="other-org",
        email="other@org.com",
        org_uuid="org_other456",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(org)
    await db.commit()
    await db.refresh(org)
    return org


@pytest.fixture
async def user(db, org):
    u = User(
        id=1,
        username="testuser",
        first_name="Test",
        last_name="User",
        email="test@example.com",
        password="hashed",
        user_uuid="user_test123",
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)

    membership = UserOrganization(
        user_id=u.id, org_id=org.id, role_id=1,
        creation_date=str(datetime.now()), update_date=str(datetime.now()),
    )
    db.add(membership)
    await db.commit()
    return u


@pytest.fixture
async def learner_user(db, org):
    """A plain member, a legitimate magic-link target.

    issue_magic_link refuses Admins, Maintainers and backoffice staff, the same rule
    issue_user_token applies: a leaked API token must not be able to borrow an
    elevated session. The `user` fixture is an Admin, so these tests need
    somebody ordinary.
    """
    u = User(
        id=77,
        username="learner",
        first_name="Lear",
        last_name="Ner",
        email="learner@example.com",
        password="hashed",
        user_uuid="user_learner77",
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)

    db.add(
        UserOrganization(
            user_id=u.id, org_id=org.id, role_id=4,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
    )
    await db.commit()
    return u


@pytest.fixture
def token_user(org, user):
    return APITokenUser(
        id=1,
        user_uuid="apitoken_test123",
        username="api_token",
        org_id=org.id,
        rights=FULL_ADMIN_API_RIGHTS,
        token_name="Test Token",
        created_by_user_id=user.id,
    )


@pytest.fixture
def other_org_token(other_org):
    return APITokenUser(
        id=2,
        user_uuid="apitoken_other456",
        username="api_token",
        org_id=other_org.id,
        rights=FULL_ADMIN_API_RIGHTS,
        token_name="Other Org Token",
        created_by_user_id=99,
    )


@pytest.fixture
async def course(db, org):
    c = Course(
        id=1,
        name="Test Course",
        description="A test course",
        public=True,
        published=True,
        open_to_contributors=False,
        org_id=org.id,
        course_uuid="course_test123",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return c


@pytest.fixture
async def unpublished_course(db, org):
    c = Course(
        id=2,
        name="Unpublished Course",
        description="Not published",
        public=False,
        published=False,
        open_to_contributors=False,
        org_id=org.id,
        course_uuid="course_unpub456",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(c)
    await db.commit()
    await db.refresh(c)
    return c


@pytest.fixture
async def chapter(db, org, course):
    ch = Chapter(
        id=1,
        name="Test Chapter",
        description="A chapter",
        org_id=org.id,
        course_id=course.id,
        chapter_uuid="chapter_test123",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(ch)
    await db.commit()
    await db.refresh(ch)
    return ch


@pytest.fixture
async def activity(db, org, course):
    a = Activity(
        id=1,
        name="Test Activity",
        activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
        activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE,
        published=True,
        org_id=org.id,
        course_id=course.id,
        activity_uuid="activity_test123",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(a)
    await db.commit()
    await db.refresh(a)
    return a


@pytest.fixture
async def chapter_activity(db, org, course, chapter, activity):
    ca = ChapterActivity(
        id=1,
        order=1,
        chapter_id=chapter.id,
        activity_id=activity.id,
        course_id=course.id,
        org_id=org.id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(ca)
    await db.commit()
    await db.refresh(ca)
    return ca


@pytest.fixture
async def foreign_activity(db, other_org):
    foreign_course = Course(
        id=200,
        name="Foreign Course",
        description="A foreign course",
        public=True,
        published=True,
        open_to_contributors=False,
        org_id=other_org.id,
        course_uuid="course_foreign200",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(foreign_course)
    await db.commit()
    await db.refresh(foreign_course)

    foreign_activity = Activity(
        id=200,
        name="Foreign Activity",
        activity_type=ActivityTypeEnum.TYPE_DYNAMIC,
        activity_sub_type=ActivitySubTypeEnum.SUBTYPE_DYNAMIC_PAGE,
        published=True,
        org_id=other_org.id,
        course_id=foreign_course.id,
        activity_uuid="activity_foreign200",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(foreign_activity)
    await db.commit()
    await db.refresh(foreign_activity)
    return foreign_activity


@pytest.fixture
def mock_request():
    """Create a minimal mock request for functions that need it."""
    scope = {"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""}
    return Request(scope)


@pytest.fixture
async def second_user(db, org):
    """A second org member, used in bulk-enroll and group-membership tests."""
    u = User(
        id=20,
        username="bob",
        first_name="Bob",
        last_name="User",
        email="bob@example.com",
        password="hashed",
        user_uuid="user_bob20",
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    membership = UserOrganization(
        user_id=u.id, org_id=org.id, role_id=4,
        creation_date=str(datetime.now()), update_date=str(datetime.now()),
    )
    db.add(membership)
    await db.commit()
    return u


@pytest.fixture
async def org_admin_user(db, org):
    """A user with the admin role in the org, required for last-admin tests."""
    u = User(
        id=30,
        username="orgadmin",
        first_name="Admin",
        last_name="Root",
        email="admin@example.com",
        password="hashed",
        user_uuid="user_admin30",
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    membership = UserOrganization(
        user_id=u.id, org_id=org.id, role_id=1,  # ADMIN_ROLE_ID
        creation_date=str(datetime.now()), update_date=str(datetime.now()),
    )
    db.add(membership)
    await db.commit()
    return u


@pytest.fixture
async def certification(db, course):
    """A Certifications row tied to the test course."""
    cert = Certifications(
        id=1,
        certification_uuid="certification_test123",
        course_id=course.id,
        config={},
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(cert)
    await db.commit()
    await db.refresh(cert)
    return cert


@pytest.fixture
async def usergroup(db, org):
    """A user group in the test org."""
    group = UserGroup(
        id=1,
        name="Test Cohort",
        description="Cohort for tests",
        org_id=org.id,
        usergroup_uuid="usergroup_test123",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(group)
    await db.commit()
    await db.refresh(group)
    return group


@pytest.fixture
async def other_org_usergroup(db, other_org):
    """A user group in a DIFFERENT org, used for cross-org tests."""
    group = UserGroup(
        id=2,
        name="Other Cohort",
        description="Cohort in a different org",
        org_id=other_org.id,
        usergroup_uuid="usergroup_other456",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(group)
    await db.commit()
    await db.refresh(group)
    return group


@pytest.fixture
async def student_role(db, org):
    """A student role in the test org, used for role-change tests."""
    role = Role(
        id=4,
        name="Student",
        description="Default student role",
        rights={},
        org_id=org.id,
        role_type=RoleTypeEnum.TYPE_ORGANIZATION,
        role_uuid="role_student_4",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(role)
    await db.commit()
    await db.refresh(role)
    return role


@pytest.fixture
async def admin_role(db, org):
    """The admin role (id=1) for role-change tests."""
    role = Role(
        id=1,
        name="Admin",
        description="Org admin role",
        rights={},
        org_id=org.id,
        role_type=RoleTypeEnum.TYPE_ORGANIZATION,
        role_uuid="role_admin_1",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(role)
    await db.commit()
    await db.refresh(role)
    return role


@pytest.fixture
def mock_admin_side_effects():
    """Mock side-effect calls (webhooks, analytics, usage, redis cache).

    These external dependencies are not available in the sqlite test environment.
    """
    patches = [
        patch("src.services.admin.admin.dispatch_webhooks", new_callable=AsyncMock),
        patch("src.services.admin.admin.track", new_callable=AsyncMock),
        patch("src.services.admin.admin.check_limits_with_usage", new_callable=AsyncMock, return_value=True),
        patch("src.services.admin.admin.increase_feature_usage", new_callable=AsyncMock, return_value=True),
        patch("src.services.admin.admin.decrease_feature_usage", new_callable=AsyncMock, return_value=True),
    ]
    started = [p.start() for p in patches]
    yield {
        "dispatch_webhooks": started[0],
        "track": started[1],
        "check_limits_with_usage": started[2],
        "increase_feature_usage": started[3],
        "decrease_feature_usage": started[4],
    }
    for p in patches:
        p.stop()


# ── Helper: patch plan check ────────────────────────────────────────────────

def _patch_plan():
    """Patch plan check to always allow (returns 'pro')."""
    return patch(
        "src.services.admin.admin.get_org_plan",
        return_value="pro",
    )


def _patch_plan_and_meets():
    """Patch both plan functions for _resolve_org_slug."""
    return [
        patch("src.services.admin.admin.get_org_plan", return_value="pro"),
        patch("src.services.admin.admin.plan_meets_requirement", return_value=True),
    ]


# ── Auth / Guard tests ─────────────────────────────────────────────────────


class TestRequireApiToken:

    def test_accepts_api_token_user(self, token_user):
        result = _require_api_token(token_user)
        assert isinstance(result, APITokenUser)
        assert result.org_id == token_user.org_id

    def test_rejects_regular_user(self):
        from src.db.users import PublicUser
        regular = PublicUser(
            id=1, email="a@b.com", username="x",
            first_name="A", last_name="B", user_uuid="u1",
        )
        with pytest.raises(HTTPException) as exc:
            _require_api_token(regular)
        assert exc.value.status_code == 403

    def test_rejects_anonymous_user(self):
        from src.db.users import AnonymousUser
        with pytest.raises(HTTPException) as exc:
            _require_api_token(AnonymousUser())
        assert exc.value.status_code == 401
        assert exc.value.headers == {"WWW-Authenticate": "Bearer"}


class TestResolveOrgSlug:

    async def test_resolves_matching_org(self, token_user, org, db):
        with _patch_plan(), patch("src.services.admin.admin.plan_meets_requirement", return_value=True):
            result = await _resolve_org_slug("test-org", token_user, db)
        assert result.id == org.id

    async def test_rejects_unknown_slug(self, token_user, db):
        with pytest.raises(HTTPException) as exc:
            await _resolve_org_slug("nonexistent", token_user, db)
        assert exc.value.status_code == 404

    async def test_rejects_mismatched_org(self, other_org_token, org, db):
        with _patch_plan(), patch("src.services.admin.admin.plan_meets_requirement", return_value=True):
            with pytest.raises(HTTPException) as exc:
                await _resolve_org_slug("test-org", other_org_token, db)
            assert exc.value.status_code == 403

    async def test_rejects_insufficient_plan(self, token_user, org, db):
        with patch("src.services.admin.admin.get_org_plan", return_value="free"), \
             patch("src.services.admin.admin.plan_meets_requirement", return_value=False):
            with pytest.raises(HTTPException) as exc:
                await _resolve_org_slug("test-org", token_user, db)
            assert exc.value.status_code == 403
            assert "Pro plan" in exc.value.detail


class TestGetUserInOrg:

    async def test_returns_user_in_org(self, user, org, db):
        result = await _get_user_in_org(user.id, org.id, db)
        assert result.id == user.id

    async def test_rejects_nonexistent_user(self, org, db):
        with pytest.raises(HTTPException) as exc:
            await _get_user_in_org(9999, org.id, db)
        assert exc.value.status_code == 404

    async def test_rejects_user_not_in_org(self, user, other_org, db):
        with pytest.raises(HTTPException) as exc:
            await _get_user_in_org(user.id, other_org.id, db)
        assert exc.value.status_code == 403


# ── Course access tests ─────────────────────────────────────────────────────


class TestCheckCourseAccess:

    async def test_public_course_accessible(self, token_user, user, course, db):
        result = await check_course_access(token_user, "course_test123", user.id, db)
        assert result["has_access"] is True
        assert result["is_public"] is True
        assert result["is_enrolled"] is False

    async def test_enrolled_user(self, token_user, user, course, db):
        trail = Trail(
            org_id=token_user.org_id, user_id=user.id,
            trail_uuid="trail_acc",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(trail)
        await db.commit()
        await db.refresh(trail)
        tr = TrailRun(
            trail_id=trail.id, course_id=course.id,
            org_id=token_user.org_id, user_id=user.id,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(tr)
        await db.commit()

        result = await check_course_access(token_user, "course_test123", user.id, db)
        assert result["has_access"] is True
        assert result["is_enrolled"] is True

    async def test_private_unenrolled(self, token_user, user, unpublished_course, db):
        result = await check_course_access(token_user, "course_unpub456", user.id, db)
        assert result["has_access"] is False
        assert result["is_enrolled"] is False

    async def test_course_not_found(self, token_user, user, db):
        with pytest.raises(HTTPException) as exc:
            await check_course_access(token_user, "nonexistent", user.id, db)
        assert exc.value.status_code == 404


# ── Enrollment endpoint tests ──────────────────────────────────────────────


class TestEnrollUser:

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_enrolls_user(self, mock_track, token_user, user, course, db, mock_request):
        result = await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        assert result is not None
        mock_track.assert_called_once()

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_duplicate_enrollment(self, mock_track, token_user, user, course, db, mock_request):
        await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        with pytest.raises(HTTPException) as exc:
            await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        assert exc.value.status_code == 400

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_enroll_course_not_found(self, mock_track, token_user, user, db, mock_request):
        with pytest.raises(HTTPException) as exc:
            await enroll_user(mock_request, token_user, user.id, "nonexistent", db)
        assert exc.value.status_code == 404


class TestUnenrollUser:

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_unenrolls_user(self, mock_track, token_user, user, course, db, mock_request):
        await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        mock_track.reset_mock()
        result = await unenroll_user(token_user, user.id, "course_test123", db)
        assert result["detail"] == "User unenrolled successfully"
        mock_track.assert_awaited_once_with(
            event_name="course_left",
            org_id=token_user.org_id,
            user_id=user.id,
            properties={"course_uuid": "course_test123"},
        )

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_unenrolls_user_and_removes_steps(self, mock_track, token_user, user, course, db, mock_request):
        await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        trail_run = (await db.execute(
            select(TrailRun).where(
                TrailRun.course_id == course.id,
                TrailRun.user_id == user.id,
                TrailRun.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert trail_run is not None

        step = TrailStep(
            trailrun_id=trail_run.id,
            activity_id=999,
            course_id=course.id,
            trail_id=trail_run.trail_id,
            org_id=token_user.org_id,
            complete=True,
            teacher_verified=False,
            grade="",
            user_id=user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(step)
        await db.commit()

        result = await unenroll_user(token_user, user.id, "course_test123", db)
        assert result["detail"] == "User unenrolled successfully"
        assert (await db.execute(select(TrailStep).where(TrailStep.id == step.id))).scalars().first() is None

    async def test_unenroll_not_enrolled(self, token_user, user, course, db):
        with pytest.raises(HTTPException) as exc:
            await unenroll_user(token_user, user.id, "course_test123", db)
        assert exc.value.status_code == 404

    async def test_course_not_found(self, token_user, user, db):
        with pytest.raises(HTTPException) as exc:
            await unenroll_user(token_user, user.id, "missing-course", db)
        assert exc.value.status_code == 404


class TestGetUserEnrollments:

    async def test_no_enrollments(self, token_user, user, db):
        result = await get_user_enrollments(token_user, user.id, db)
        assert result.runs == []

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_with_enrollments(self, mock_track, token_user, user, course, db, mock_request):
        await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        result = await get_user_enrollments(token_user, user.id, db)
        assert len(result.runs) == 1


# ── Progress endpoint tests ────────────────────────────────────────────────


class TestGetUserProgress:

    async def test_zero_progress(self, token_user, user, course, chapter_activity, db):
        result = await get_user_progress(token_user, user.id, "course_test123", db)
        assert result["total_activities"] == 1
        assert result["completed_activities"] == 0
        assert result["completion_percentage"] == 0

    async def test_course_not_found(self, token_user, user, db):
        with pytest.raises(HTTPException) as exc:
            await get_user_progress(token_user, user.id, "nonexistent", db)
        assert exc.value.status_code == 404


class TestCompleteActivity:

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=False)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_completes_activity(self, mock_track, mock_cert, token_user, user, activity, course, db, mock_request):
        result = await complete_activity(mock_request, token_user, user.id, "activity_test123", db)
        assert result["completed"] is True
        assert result["is_new_completion"] is True
        assert result["course_completed"] is False

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=False)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_idempotent_completion(self, mock_track, mock_cert, token_user, user, activity, course, db, mock_request):
        await complete_activity(mock_request, token_user, user.id, "activity_test123", db)
        result = await complete_activity(mock_request, token_user, user.id, "activity_test123", db)
        assert result["is_new_completion"] is False

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=False)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_activity_not_found(self, mock_track, mock_cert, token_user, user, db, mock_request):
        with pytest.raises(HTTPException) as exc:
            await complete_activity(mock_request, token_user, user.id, "nonexistent", db)
        assert exc.value.status_code == 404

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=True)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_course_completion_triggered(self, mock_track, mock_cert, token_user, user, chapter_activity, activity, course, db, mock_request):
        # course_completed now reflects ACTUAL completion (is_course_fully_completed),
        # not the certificate helper's return, so the activity must be wired into
        # the course (chapter_activity) and be the only one for completing it to
        # finish the course.
        result = await complete_activity(mock_request, token_user, user.id, "activity_test123", db)
        assert result["course_completed"] is True

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=False)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_cross_org_blocked(self, mock_track, mock_cert, token_user, user, foreign_activity, db, mock_request):
        with pytest.raises(HTTPException) as exc:
            await complete_activity(mock_request, token_user, user.id, "activity_foreign200", db)
        assert exc.value.status_code == 404


class TestUncompleteActivity:

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=False)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_uncompletes_activity(self, mock_track, mock_cert, token_user, user, activity, course, db, mock_request):
        await complete_activity(mock_request, token_user, user.id, "activity_test123", db)
        result = await uncomplete_activity(token_user, user.id, "activity_test123", db)
        assert result["completed"] is False

    async def test_uncomplete_not_completed(self, token_user, user, activity, course, db):
        # Should succeed silently even if not completed
        result = await uncomplete_activity(token_user, user.id, "activity_test123", db)
        assert result["completed"] is False

    async def test_activity_not_found(self, token_user, user, db):
        with pytest.raises(HTTPException) as exc:
            await uncomplete_activity(token_user, user.id, "nonexistent", db)
        assert exc.value.status_code == 404

    async def test_cross_org_blocked(self, token_user, user, foreign_activity, db, mock_request):
        with pytest.raises(HTTPException) as exc:
            await uncomplete_activity(token_user, user.id, "activity_foreign200", db)
        assert exc.value.status_code == 404


class TestCompleteCourse:

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=False)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_no_activities(self, mock_track, mock_cert, token_user, user, course, db, mock_request):
        result = await complete_course(mock_request, token_user, user.id, "course_test123", db)
        assert result["completed_count"] == 0
        assert result["total_activities"] == 0
        assert result["course_completed"] is False
        # The router's response model must accept the empty-course result.
        from src.routers.admin import CourseCompletionResponse
        CourseCompletionResponse(**result)
        mock_cert.assert_not_awaited()
        mock_track.assert_not_awaited()

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=True)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_completes_course(self, mock_track, mock_cert, token_user, user, course, chapter_activity, db, mock_request):
        result = await complete_course(mock_request, token_user, user.id, "course_test123", db)
        assert result["completed_count"] == 1
        assert result["total_activities"] == 1
        assert result["certificate_awarded"] is True
        mock_cert.assert_awaited_once()
        mock_track.assert_awaited_once()

    async def test_course_not_found(self, token_user, user, db, mock_request):
        with pytest.raises(HTTPException) as exc:
            await complete_course(mock_request, token_user, user.id, "missing-course", db)
        assert exc.value.status_code == 404


class TestGetAllUserProgress:

    async def test_no_enrollments(self, token_user, user, db):
        result = await get_all_user_progress(token_user, user.id, db)
        assert result == []

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_with_enrollment(self, mock_track, token_user, user, course, chapter_activity, db, mock_request):
        await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        result = await get_all_user_progress(token_user, user.id, db)
        assert len(result) == 1
        assert result[0]["course_uuid"] == "course_test123"
        assert result[0]["total_activities"] == 1
        assert result[0]["completed_activities"] == 0

    async def test_skips_missing_course(self, token_user, user, db):
        trail = Trail(
            org_id=token_user.org_id,
            user_id=user.id,
            trail_uuid="trail_missing_course",
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(trail)
        await db.commit()
        await db.refresh(trail)

        trail_run = TrailRun(
            trail_id=trail.id,
            course_id=999,
            org_id=token_user.org_id,
            user_id=user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(trail_run)
        await db.commit()

        result = await get_all_user_progress(token_user, user.id, db)
        assert result == []


class TestGetUserTrailDetail:

    @pytest.fixture
    async def course_chapter(self, db, org, course, chapter):
        from src.db.courses.course_chapters import CourseChapter
        cc = CourseChapter(
            order=1,
            course_id=course.id,
            chapter_id=chapter.id,
            org_id=org.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(cc)
        await db.commit()
        await db.refresh(cc)
        return cc

    async def test_no_trail_returns_empty_shell(self, token_user, user, db):
        result = await get_user_trail_detail(token_user, user.id, db)
        assert result["trail_uuid"] is None
        assert result["user_id"] == user.id
        assert result["org_id"] == token_user.org_id
        assert result["courses"] == []

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_full_breakdown_with_enrollment(
        self, mock_track, token_user, user, course, course_chapter, chapter_activity, db, mock_request,
    ):
        await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        result = await get_user_trail_detail(token_user, user.id, db)

        assert result["trail_uuid"] is not None
        assert len(result["courses"]) == 1
        course_block = result["courses"][0]
        assert course_block["course_uuid"] == "course_test123"
        assert course_block["status"] == "STATUS_IN_PROGRESS"
        assert course_block["total_activities"] == 1
        assert course_block["completed_activities"] == 0
        assert course_block["completion_percentage"] == 0
        assert len(course_block["chapters"]) == 1
        chap = course_block["chapters"][0]
        assert chap["chapter_uuid"] == "chapter_test123"
        assert len(chap["activities"]) == 1
        act = chap["activities"][0]
        assert act["activity_uuid"] == "activity_test123"
        assert act["completed"] is False
        assert act["completed_at"] is None

    @patch("src.services.admin.admin.check_course_completion_and_create_certificate", new_callable=AsyncMock, return_value=False)
    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_reflects_activity_completion(
        self, mock_track, mock_cert, token_user, user, activity, course, course_chapter, chapter_activity, db, mock_request,
    ):
        await complete_activity(mock_request, token_user, user.id, "activity_test123", db)
        result = await get_user_trail_detail(token_user, user.id, db)

        course_block = result["courses"][0]
        assert course_block["completed_activities"] == 1
        assert course_block["completion_percentage"] == 100.0
        act = course_block["chapters"][0]["activities"][0]
        assert act["completed"] is True
        assert act["completed_at"] is not None

    @patch("src.services.admin.admin.track", new_callable=AsyncMock)
    async def test_filter_by_course_uuid(
        self, mock_track, token_user, user, course, course_chapter, chapter_activity, db, mock_request,
    ):
        await enroll_user(mock_request, token_user, user.id, "course_test123", db)
        result = await get_user_trail_detail(
            token_user, user.id, db, course_uuid="course_test123",
        )
        assert len(result["courses"]) == 1
        assert result["courses"][0]["course_uuid"] == "course_test123"

    async def test_filter_by_course_uuid_without_enrollment(
        self, token_user, user, course, course_chapter, chapter_activity, db,
    ):
        # No enrollment row, but admin can still see the breakdown for that course.
        result = await get_user_trail_detail(
            token_user, user.id, db, course_uuid="course_test123",
        )
        assert len(result["courses"]) == 1
        course_block = result["courses"][0]
        assert course_block["status"] is None
        assert course_block["enrolled_at"] is None
        assert course_block["total_activities"] == 1

    async def test_filter_by_course_uuid_not_found(self, token_user, user, db):
        with pytest.raises(HTTPException) as exc:
            await get_user_trail_detail(token_user, user.id, db, course_uuid="nonexistent")
        assert exc.value.status_code == 404


class TestGetUserCertificates:

    async def test_no_certificates(self, token_user, user, db):
        result = await get_user_certificates(token_user, user.id, db)
        assert result == []

    async def test_returns_filtered_certificates(self, token_user, user, other_org, db):
        valid_course = Course(
            id=101,
            name="Valid Course",
            description="A valid course",
            public=True,
            published=True,
            open_to_contributors=False,
            org_id=token_user.org_id,
            course_uuid="course_valid101",
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        other_course = Course(
            id=102,
            name="Other Course",
            description="Not in org",
            public=True,
            published=True,
            open_to_contributors=False,
            org_id=other_org.id,
            course_uuid="course_other102",
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(valid_course)
        db.add(other_course)
        await db.commit()

        valid_cert = Certifications(
            id=201,
            certification_uuid="cert_201",
            course_id=valid_course.id,
            config={"level": "gold"},
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        other_cert = Certifications(
            id=202,
            certification_uuid="cert_202",
            course_id=other_course.id,
            config={"level": "silver"},
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(valid_cert)
        db.add(other_cert)
        await db.commit()

        valid_user_cert = CertificateUser(
            id=301,
            user_id=user.id,
            certification_id=valid_cert.id,
            user_certification_uuid="user_cert_301",
            created_at=str(datetime.now()),
            updated_at=str(datetime.now()),
        )
        missing_cert_user = CertificateUser(
            id=302,
            user_id=user.id,
            certification_id=9999,
            user_certification_uuid="user_cert_302",
            created_at=str(datetime.now()),
            updated_at=str(datetime.now()),
        )
        other_org_user_cert = CertificateUser(
            id=303,
            user_id=user.id,
            certification_id=other_cert.id,
            user_certification_uuid="user_cert_303",
            created_at=str(datetime.now()),
            updated_at=str(datetime.now()),
        )
        db.add(valid_user_cert)
        db.add(missing_cert_user)
        db.add(other_org_user_cert)
        await db.commit()

        result = await get_user_certificates(token_user, user.id, db)
        assert len(result) == 1
        assert result[0]["certificate_user"]["user_certification_uuid"] == "user_cert_301"
        assert result[0]["certification"]["certification_uuid"] == "cert_201"
        assert result[0]["course"]["course_uuid"] == "course_valid101"


# ── Auth token endpoint tests ──────────────────────────────────────────────


class TestIssueUserToken:

    @pytest.fixture
    def reader_token(self, token_user):
        """Impersonation needs the token to actually hold users.action_update."""
        token_user.rights = {"users": {"action_read": True, "action_update": True}}
        return token_user

    @pytest.fixture
    async def member(self, org, db):
        """A non-privileged target; admins/maintainers cannot be impersonated."""
        u = User(
            id=77,
            username="member",
            first_name="Mem",
            last_name="Ber",
            email="member@example.com",
            password="hashed",
            user_uuid="user_member77",
        )
        db.add(u)
        await db.commit()
        await db.refresh(u)
        db.add(UserOrganization(
            user_id=u.id, org_id=org.id, role_id=4,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        ))
        await db.commit()
        return u

    @patch("src.services.auth.session.track", new_callable=AsyncMock)
    @patch("src.services.admin.admin.create_access_token", return_value="jwt_test_token")
    async def test_issues_token(self, mock_create, mock_track, reader_token, member, db):
        result = await issue_user_token(reader_token, member.id, db)
        mock_track.assert_awaited_once_with(
            event_name="user_logged_in",
            org_id=reader_token.org_id,
            user_id=member.id,
            properties={"login_method": "token_exchange"},
        )
        assert result["access_token"] == "jwt_test_token"
        assert result["token_type"] == "bearer"
        assert result["user_id"] == member.id
        assert result["user_uuid"] == member.user_uuid

    async def test_user_not_found(self, reader_token, db):
        with pytest.raises(HTTPException) as exc:
            await issue_user_token(reader_token, 9999, db)
        assert exc.value.status_code == 404

    async def test_user_not_in_org(self, token_user, other_org, db):
        # Create user only in other_org
        u = User(
            id=99,
            username="outsider",
            first_name="Out",
            last_name="Sider",
            email="out@example.com",
            password="hashed",
            user_uuid="user_out99",
        )
        db.add(u)
        await db.commit()
        membership = UserOrganization(
            user_id=u.id, org_id=other_org.id, role_id=1,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(membership)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await issue_user_token(token_user, u.id, db)
        assert exc.value.status_code == 403


# ── Provision user tests ────────────────────────────────────────────────────


class TestProvisionUser:

    async def test_creates_user_and_membership(self, token_user, student_role, mock_request, db, mock_admin_side_effects):
        result = await provision_user(
            token_user=token_user,
            email="new@example.com",
            username="newuser",
            first_name="New",
            last_name="User",
            password=None,
            role_id=4,
            request=mock_request,
            db_session=db,
        )
        assert result.email == "new@example.com"
        assert result.email_verified is True

        membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == result.id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert membership is not None
        assert membership.role_id == 4
        mock_admin_side_effects["check_limits_with_usage"].assert_called_once()
        mock_admin_side_effects["increase_feature_usage"].assert_called_once()
        mock_admin_side_effects["track"].assert_any_await(
            event_name="user_joined_org",
            org_id=token_user.org_id,
            user_id=result.id,
            properties={"join_method": "admin_api"},
        )

    async def test_dashboard_role_provision_enforces_admin_seat(
        self, token_user, student_role, mock_request, db, mock_admin_side_effects
    ):
        # When the provisioned role grants dashboard access, the admin-seat cap
        # is checked (a new membership always consumes a seat).
        with patch(
            "src.services.admin.admin._role_grants_dashboard_access", return_value=True
        ), patch(
            "src.services.admin.admin.check_admin_seat_limit", new_callable=AsyncMock
        ) as seat_check:
            await provision_user(
                token_user=token_user,
                email="seat@example.com",
                username="seatuser",
                first_name="", last_name="", password=None, role_id=4,
                request=mock_request, db_session=db,
            )
        seat_check.assert_awaited_once()

    async def test_duplicate_email_in_org_rejected(self, token_user, user, student_role, mock_request, db, mock_admin_side_effects):
        # `user` is already a member of token_user's org via the fixture
        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email=user.email,
                username="different",
                first_name="", last_name="", password=None, role_id=4,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 409

    async def test_existing_user_in_other_org_is_refused(self, token_user, other_org, student_role, mock_request, db, mock_admin_side_effects):
        # A token must not claim someone else's global account into its org.
        foreign = User(
            id=42,
            username="foreign",
            first_name="Foreign",
            last_name="Person",
            email="foreign@example.com",
            password="hashed",
            user_uuid="user_foreign",
        )
        db.add(foreign)
        await db.commit()
        db.add(UserOrganization(
            user_id=foreign.id, org_id=other_org.id, role_id=4,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        ))
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="foreign@example.com",
                username="ignored_username",
                first_name="ignored", last_name="ignored",
                password=None, role_id=4,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 409
        membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == foreign.id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert membership is None
        mock_admin_side_effects["increase_feature_usage"].assert_not_called()

    async def test_orgless_user_is_refused(self, token_user, student_role, mock_request, db, mock_admin_side_effects):
        # An account with no org (e.g. a platform signup) is still someone's.
        orphan = User(
            id=99,
            username="orphan",
            first_name="Orph", last_name="An",
            email="orphan@example.com",
            password="hashed",
            user_uuid="user_orphan",
        )
        db.add(orphan)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="orphan@example.com",
                username="newname",
                first_name="", last_name="", password=None, role_id=4,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 409

    async def test_duplicate_username_rejected(self, token_user, user, student_role, mock_request, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="unique@example.com",
                username=user.username,
                first_name="", last_name="", password=None, role_id=4,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 400

    async def test_weak_password_rejected(self, token_user, student_role, mock_request, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="weak@example.com",
                username="weakuser",
                first_name="", last_name="",
                password="short",
                role_id=4,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 400

    async def test_member_limit_enforced(self, token_user, student_role, mock_request, db, mock_admin_side_effects):
        mock_admin_side_effects["check_limits_with_usage"].side_effect = HTTPException(
            status_code=403, detail="Usage Limit has been reached for Members"
        )
        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="over@example.com",
                username="overuser",
                first_name="", last_name="", password=None, role_id=4,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403

    async def test_unknown_role_rejected(self, token_user, mock_request, db, mock_admin_side_effects):
        # No role with id=999 exists, so this must 400 before any user record is created.
        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="norole@example.com",
                username="noroleuser",
                first_name="", last_name="", password=None, role_id=999,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 400
        assert "Role" in str(exc.value.detail)
        # No user should have been created
        assert (await db.execute(select(User).where(User.email == "norole@example.com"))).scalars().first() is None

    async def test_foreign_org_role_rejected(self, token_user, other_org, mock_request, db, mock_admin_side_effects):
        # A role belonging to a different org must not be grantable.
        foreign_role = Role(
            id=77, name="ForeignRole", description="", rights={},
            org_id=other_org.id,
            role_type=RoleTypeEnum.TYPE_ORGANIZATION,
            role_uuid="role_foreign_77",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(foreign_role)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="x@example.com",
                username="xuser",
                first_name="", last_name="", password=None, role_id=77,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403
        assert "organization" in str(exc.value.detail).lower()
        assert (await db.execute(select(User).where(User.email == "x@example.com"))).scalars().first() is None

    async def test_global_role_accepted(self, token_user, mock_request, db, mock_admin_side_effects):
        # A global role (org_id=None) must be grantable by any org's token.
        global_role = Role(
            id=55, name="GlobalRole", description="", rights={},
            org_id=None,
            role_type=RoleTypeEnum.TYPE_GLOBAL,
            role_uuid="role_global_55",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(global_role)
        await db.commit()

        result = await provision_user(
            token_user=token_user,
            email="global@example.com",
            username="globaluser",
            first_name="", last_name="", password=None, role_id=55,
            request=mock_request, db_session=db,
        )
        membership = (await db.execute(
            select(UserOrganization).where(UserOrganization.user_id == result.id)
        )).scalars().first()
        assert membership is not None
        assert membership.role_id == 55

    async def test_admin_role_rejected(self, token_user, mock_request, db, mock_admin_side_effects):
        # API tokens must never grant Admin (role_id=1), even when the creator is admin.
        admin_role = Role(
            id=1, name="Admin", description="", rights={},
            org_id=None,
            role_type=RoleTypeEnum.TYPE_GLOBAL,
            role_uuid="role_admin_1",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(admin_role)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="elev@example.com",
                username="elevuser",
                first_name="", last_name="", password=None, role_id=1,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403
        assert "Admin" in str(exc.value.detail) or "Maintainer" in str(exc.value.detail)
        assert (await db.execute(select(User).where(User.email == "elev@example.com"))).scalars().first() is None

    async def test_maintainer_role_rejected(self, token_user, mock_request, db, mock_admin_side_effects):
        # Same guard for Maintainer (role_id=2).
        maintainer_role = Role(
            id=2, name="Maintainer", description="", rights={},
            org_id=None,
            role_type=RoleTypeEnum.TYPE_GLOBAL,
            role_uuid="role_maintainer_2",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(maintainer_role)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="mnt@example.com",
                username="mntuser",
                first_name="", last_name="", password=None, role_id=2,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403
        assert "Admin" in str(exc.value.detail) or "Maintainer" in str(exc.value.detail)
        assert (await db.execute(select(User).where(User.email == "mnt@example.com"))).scalars().first() is None

    async def test_creator_no_longer_member_rejected(self, token_user, user, student_role, mock_request, db, mock_admin_side_effects):
        # If the user who created the token is no longer a member of the org,
        # the token can't be used to provision anyone, even into a low-priv role.
        creator_membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == token_user.created_by_user_id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert creator_membership is not None
        await db.delete(creator_membership)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="orphan@example.com",
                username="orphanuser",
                first_name="", last_name="", password=None, role_id=4,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403
        assert "creator" in str(exc.value.detail).lower()
        assert (await db.execute(select(User).where(User.email == "orphan@example.com"))).scalars().first() is None

    async def test_creator_privilege_cap_rejects_higher_role(self, token_user, user, mock_request, db, mock_admin_side_effects):
        # Demote the token creator to role 4 (User), then attempt to grant role 3
        # (Instructor, higher privilege). Must be rejected by the creator-cap layer.
        creator_membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == token_user.created_by_user_id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert creator_membership is not None
        creator_membership.role_id = 4
        db.add(creator_membership)
        await db.commit()

        instructor_role = Role(
            id=3, name="Instructor", description="", rights={},
            org_id=None,
            role_type=RoleTypeEnum.TYPE_GLOBAL,
            role_uuid="role_instructor_3",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(instructor_role)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="escal@example.com",
                username="escaluser",
                first_name="", last_name="", password=None, role_id=3,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403
        assert "higher privilege" in str(exc.value.detail).lower()
        assert (await db.execute(select(User).where(User.email == "escal@example.com"))).scalars().first() is None

    async def test_creator_can_grant_same_or_lower_role(self, token_user, user, student_role, mock_request, db, mock_admin_side_effects):
        # Creator at Instructor (role 3) granting role 4 (User) must succeed.
        creator_membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == token_user.created_by_user_id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert creator_membership is not None
        creator_membership.role_id = 3
        db.add(creator_membership)
        await db.commit()

        result = await provision_user(
            token_user=token_user,
            email="ok@example.com",
            username="okuser",
            first_name="", last_name="", password=None, role_id=4,
            request=mock_request, db_session=db,
        )
        assert result.email == "ok@example.com"
        membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == result.id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert membership is not None
        assert membership.role_id == 4

    async def test_creator_user_role_cannot_grant_custom_role(self, token_user, user, mock_request, db, mock_admin_side_effects):
        # Creator demoted to User (role 4, priority 3) tries to grant a custom
        # role with id outside _ROLE_PRIORITY (e.g. id=99). Custom role gets the
        # default priority (2), which is *higher* privilege than the creator's
        # priority (3), so the cap layer must deny. Exercises the
        # _role_priority default-branch on the cap-deny path.
        creator_membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == token_user.created_by_user_id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert creator_membership is not None
        creator_membership.role_id = 4
        db.add(creator_membership)
        await db.commit()

        custom_role = Role(
            id=99, name="CustomRole", description="", rights={},
            org_id=token_user.org_id,
            role_type=RoleTypeEnum.TYPE_ORGANIZATION,
            role_uuid="role_custom_99",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(custom_role)
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await provision_user(
                token_user=token_user,
                email="custcap@example.com",
                username="custcapuser",
                first_name="", last_name="", password=None, role_id=99,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403
        assert "higher privilege" in str(exc.value.detail).lower()
        assert (await db.execute(select(User).where(User.email == "custcap@example.com"))).scalars().first() is None


# ── Remove user from org tests ──────────────────────────────────────────────


class TestRemoveUserFromOrg:

    async def test_removes_membership(self, token_user, second_user, db, mock_admin_side_effects):
        result = await remove_user_from_org_admin(token_user, second_user.id, db)
        assert result["detail"] == "User removed from org"
        mock_admin_side_effects["track"].assert_awaited_once_with(
            event_name="user_removed_from_org",
            org_id=token_user.org_id,
            user_id=second_user.id,
        )

        membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == second_user.id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert membership is None

    async def test_clears_the_access_left_behind(self, token_user, second_user, db, mock_admin_side_effects):
        now = str(datetime.now())
        group = UserGroup(
            org_id=token_user.org_id, name="Staff", description="", usergroup_uuid="usergroup_staff",
            creation_date=now, update_date=now,
        )
        db.add(group)
        await db.commit()
        await db.refresh(group)
        db.add(UserGroupUser(
            usergroup_id=group.id, user_id=second_user.id, org_id=token_user.org_id,
            creation_date=now, update_date=now,
        ))
        db.add(APIToken(
            token_uuid="apitoken_theirs", name="Theirs", token_prefix="lh_theirs", token_hash="x",
            org_id=token_user.org_id, created_by_user_id=second_user.id, is_active=True,
            creation_date=now, update_date=now,
        ))
        sent = datetime.now(timezone.utc)
        db.add(OrgInvitation(
            invitation_uuid="invitation_theirs", org_id=token_user.org_id, email=second_user.email.lower(),
            expires_at=sent + timedelta(days=3), created_at=sent, updated_at=sent,
        ))
        await db.commit()

        await remove_user_from_org_admin(token_user, second_user.id, db)

        assert (await db.execute(
            select(UserGroupUser).where(UserGroupUser.user_id == second_user.id)
        )).scalars().all() == []
        theirs = (await db.execute(
            select(APIToken).where(APIToken.token_uuid == "apitoken_theirs").execution_options(populate_existing=True)
        )).scalars().one()
        assert theirs.is_active is False
        invitation = (await db.execute(
            select(OrgInvitation).where(OrgInvitation.invitation_uuid == "invitation_theirs")
            .execution_options(populate_existing=True)
        )).scalars().one()
        assert invitation.status == InvitationStatus.REVOKED.value

        still_exists = (await db.execute(select(User).where(User.id == second_user.id))).scalars().first()
        assert still_exists is not None

    async def test_last_admin_blocked(self, org, org_admin_user, db, mock_admin_side_effects):
        admin_token = APITokenUser(
            id=77,
            user_uuid="apitoken_admin",
            username="api_token",
            org_id=org.id,
            rights=FULL_ADMIN_API_RIGHTS,
            token_name="Admin Token",
            created_by_user_id=org_admin_user.id,
        )
        with pytest.raises(HTTPException) as exc:
            await remove_user_from_org_admin(admin_token, org_admin_user.id, db)
        # Admin targets are refused outright, before the last-admin guard.
        assert exc.value.status_code == 403

    async def test_user_not_in_org(self, token_user, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await remove_user_from_org_admin(token_user, 9999, db)
        assert exc.value.status_code == 404


# ── Get user by email tests ─────────────────────────────────────────────────


class TestGetUserByEmail:

    async def test_finds_user_in_org(self, token_user, user, db):
        result = await get_user_by_email(token_user, user.email, db)
        assert result.id == user.id
        assert result.email == user.email

    async def test_user_in_other_org_returns_404(self, token_user, other_org, db):
        outsider = User(
            id=50, username="outsider50", first_name="Out", last_name="Sider",
            email="outsider50@example.com", password="hashed", user_uuid="user_out50",
        )
        db.add(outsider)
        await db.commit()
        db.add(UserOrganization(
            user_id=outsider.id, org_id=other_org.id, role_id=1,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        ))
        await db.commit()

        with pytest.raises(HTTPException) as exc:
            await get_user_by_email(token_user, "outsider50@example.com", db)
        assert exc.value.status_code == 404

    async def test_nonexistent_email_returns_404(self, token_user, db):
        with pytest.raises(HTTPException) as exc:
            await get_user_by_email(token_user, "nobody@example.com", db)
        assert exc.value.status_code == 404


# ── Magic link tests ────────────────────────────────────────────────────────


class TestIssueMagicLink:

    @patch("src.services.admin.admin.get_org_signup_base_url", new_callable=AsyncMock, return_value="https://academy.example.com")
    @patch("src.services.admin.admin.create_access_token", return_value="magic_jwt_abc")
    async def test_issues_link(self, mock_create, mock_org_base, token_user, learner_user, mock_request, db):
        result = await issue_magic_link(
            token_user=token_user,
            user_id=learner_user.id,
            redirect_to="/course/foo",
            ttl_seconds=300,
            org_slug="test-org",
            request=mock_request,
            db_session=db,
        )
        assert result["token"] == "magic_jwt_abc"
        # The link opens the redeeming page on the org's own site, not the API.
        assert result["url"] == "https://academy.example.com/auth/magic?token=magic_jwt_abc&next=%2Fcourse%2Ffoo"
        assert "expires_at" in result
        # Built for the token's org, so a custom domain wins over the request host.
        assert mock_org_base.call_args.kwargs["org_id"] == token_user.org_id

        call_kwargs = mock_create.call_args.kwargs
        assert call_kwargs["data"]["purpose"] == "magic_link"
        assert call_kwargs["data"]["redirect_to"] == "/course/foo"
        assert call_kwargs["data"]["jti"]

    @patch("src.services.admin.admin.get_base_url_from_request", return_value="https://myorg.example.com")
    @patch("src.services.admin.admin.get_org_signup_base_url", new_callable=AsyncMock, return_value="")
    @patch("src.services.admin.admin.create_access_token", return_value="magic_jwt_abc")
    async def test_falls_back_to_request_host_without_org_site(self, _create, _org_base, _base, token_user, learner_user, mock_request, db):
        result = await issue_magic_link(
            token_user=token_user, user_id=learner_user.id, redirect_to=None,
            ttl_seconds=300, org_slug="test-org", request=mock_request, db_session=db,
        )
        assert result["url"] == "https://myorg.example.com/auth/magic?token=magic_jwt_abc"

    @patch("src.services.admin.admin.get_base_url_from_request", return_value="https://myorg.example.com")
    @patch("src.services.admin.admin.create_access_token", return_value="magic_jwt_clamp")
    async def test_ttl_clamped_low(self, mock_create, mock_base_url, token_user, learner_user, mock_request, db):
        await issue_magic_link(
            token_user=token_user, user_id=learner_user.id, redirect_to=None,
            ttl_seconds=10,
            org_slug="test-org", request=mock_request, db_session=db,
        )
        expires_delta = mock_create.call_args.kwargs["expires_delta"]
        assert expires_delta.total_seconds() == 60

    @patch("src.services.admin.admin.get_base_url_from_request", return_value="https://myorg.example.com")
    @patch("src.services.admin.admin.create_access_token", return_value="magic_jwt_clamp")
    async def test_ttl_clamped_high(self, mock_create, mock_base_url, token_user, learner_user, mock_request, db):
        await issue_magic_link(
            token_user=token_user, user_id=learner_user.id, redirect_to=None,
            ttl_seconds=10000,
            org_slug="test-org", request=mock_request, db_session=db,
        )
        expires_delta = mock_create.call_args.kwargs["expires_delta"]
        assert expires_delta.total_seconds() == 900

    async def test_user_not_in_org(self, token_user, mock_request, db):
        with pytest.raises(HTTPException) as exc:
            await issue_magic_link(
                token_user=token_user, user_id=9999, redirect_to=None,
                ttl_seconds=300, org_slug="test-org",
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 404

    @patch("src.services.admin.admin.get_base_url_from_request", return_value="https://myorg.example.com")
    @patch("src.services.admin.admin.create_access_token", return_value="magic_jwt_x")
    async def test_rejects_absolute_redirect(self, mock_create, mock_base_url, token_user, learner_user, mock_request, db):
        with pytest.raises(HTTPException) as exc:
            await issue_magic_link(
                token_user=token_user, user_id=learner_user.id,
                redirect_to="https://evil.com/phish",
                ttl_seconds=300, org_slug="test-org",
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 400

    @patch("src.services.admin.admin.get_base_url_from_request", return_value="https://myorg.example.com")
    @patch("src.services.admin.admin.create_access_token", return_value="magic_jwt_x")
    async def test_rejects_protocol_relative_redirect(self, mock_create, mock_base_url, token_user, learner_user, mock_request, db):
        with pytest.raises(HTTPException) as exc:
            await issue_magic_link(
                token_user=token_user, user_id=learner_user.id,
                redirect_to="//evil.com/phish",
                ttl_seconds=300, org_slug="test-org",
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 400

    @patch("src.services.admin.admin.get_base_url_from_request", return_value="https://myorg.example.com")
    @patch("src.services.admin.admin.create_access_token", return_value="magic_jwt_x")
    async def test_rejects_non_slash_redirect(self, mock_create, mock_base_url, token_user, learner_user, mock_request, db):
        with pytest.raises(HTTPException) as exc:
            await issue_magic_link(
                token_user=token_user, user_id=learner_user.id,
                redirect_to="course/foo",  # missing leading slash
                ttl_seconds=300, org_slug="test-org",
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 400


    async def test_refuses_to_link_into_an_admin_account(
        self, token_user, user, mock_request, db
    ):
        """Consuming a magic link mints a full session for the target.

        Leaving the impersonation check off here made this route a way around
        the rule rather than a variation on it: a token barred from issuing a
        session for an Admin directly could mail itself one instead.
        """
        with pytest.raises(HTTPException) as exc:
            await issue_magic_link(
                token_user=token_user,
                user_id=user.id,
                redirect_to=None,
                ttl_seconds=300,
                org_slug="test-org",
                request=mock_request,
                db_session=db,
            )
        assert exc.value.status_code == 403


class TestMagicLinkConsume:

    # Session minting now happens inside issue_session_or_challenge, so the
    # patch targets follow it there.
    @patch("src.services.auth.session.create_refresh_token", return_value="refresh_consumed")
    @patch("src.services.auth.session.create_access_token", return_value="access_consumed")
    async def test_valid_token(self, mock_access, mock_refresh, token_user, learner_user, db):
        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {
                "sub": learner_user.email,
                "purpose": "magic_link",
                "type": "access",
                "jti": "test-jti",
                "exp": 4102444800,
                "org_id": token_user.org_id,
                "redirect_to": "/course/bar",
            }
            consumed_user, access, refresh, redirect, mfa_token = await consume_magic_link_token(
                token="fake_token", db_session=db,
            )
        assert consumed_user.id == learner_user.id
        assert access == "access_consumed"
        assert refresh == "refresh_consumed"
        assert redirect == "/course/bar"
        assert mfa_token is None

    @patch("src.services.auth.session.create_access_token", return_value="unused")
    async def test_enrolled_user_gets_challenge_not_session(self, mock_access, token_user, learner_user, db):
        """A magic link for a 2FA-enabled user must not mint a session."""
        from datetime import datetime as _dt
        from src.db.user_mfa import UserMFA

        db.add(
            UserMFA(
                user_id=learner_user.id,
                secret_encrypted="ciphertext",
                confirmed_at=str(_dt.now()),
                creation_date=str(_dt.now()),
                update_date=str(_dt.now()),
            )
        )
        await db.commit()

        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {
                "sub": learner_user.email,
                "purpose": "magic_link",
                "type": "access",
                "jti": "test-jti",
                "exp": 4102444800,
                "org_id": token_user.org_id,
                "redirect_to": "/course/bar",
            }
            _u, access, refresh, redirect, mfa_token = await consume_magic_link_token(
                token="fake_token", db_session=db,
            )
        assert access is None
        assert refresh is None
        assert mfa_token is not None
        assert redirect == "/course/bar"

    async def test_invalid_token(self, db):
        with patch("src.security.auth.decode_jwt", side_effect=Exception("bad")):
            with pytest.raises(HTTPException) as exc:
                await consume_magic_link_token(token="bogus", db_session=db)
            assert exc.value.status_code == 401

    async def test_token_without_jti_rejected(self, token_user, learner_user, db):
        """Every issued link has a jti; one without it is incomplete, not exempt."""
        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {
                "sub": learner_user.email,
                "purpose": "magic_link",
                "type": "access",
                "exp": 4102444800,
                "org_id": token_user.org_id,
            }
            with pytest.raises(HTTPException) as exc:
                await consume_magic_link_token(token="t", db_session=db)
        assert exc.value.status_code == 410

    @patch("src.services.auth.session.create_refresh_token", return_value="r")
    @patch("src.services.auth.session.create_access_token", return_value="a")
    async def test_second_use_rejected(self, _a, _r, token_user, learner_user, db):
        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {
                "sub": learner_user.email,
                "purpose": "magic_link",
                "type": "access",
                "jti": "test-jti",
                "exp": 4102444800,
                "org_id": token_user.org_id,
            }
            await consume_magic_link_token(token="t", db_session=db)
            with pytest.raises(HTTPException) as exc:
                await consume_magic_link_token(token="t", db_session=db)
        assert exc.value.status_code == 410
        assert exc.value.detail["code"] == "MAGIC_LINK_USED"

    async def test_admin_target_refused_at_redemption(self, token_user, user, db):
        """A link for someone the token may no longer sign in (here an org
        Admin, e.g. promoted after the link was issued) is refused on click."""
        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {
                "sub": user.email,
                "purpose": "magic_link",
                "type": "access",
                "jti": "test-jti",
                "exp": 4102444800,
                "org_id": token_user.org_id,
            }
            with pytest.raises(HTTPException) as exc:
                await consume_magic_link_token(token="t", db_session=db)
        assert exc.value.status_code == 410
        assert exc.value.detail["code"] == "MAGIC_LINK_INVALID"

    async def test_wrong_purpose(self, learner_user, db):
        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {"sub": learner_user.email, "purpose": "other"}
            with pytest.raises(HTTPException) as exc:
                await consume_magic_link_token(token="t", db_session=db)
            assert exc.value.status_code == 410

    async def test_user_no_longer_member(self, learner_user, other_org, db):
        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {
                "sub": learner_user.email,
                "purpose": "magic_link",
                "type": "access",
                "jti": "test-jti",
                "exp": 4102444800,
                "org_id": other_org.id,  # user is not in other_org
                "redirect_to": "",
            }
            with pytest.raises(HTTPException) as exc:
                await consume_magic_link_token(token="t", db_session=db)
            assert exc.value.status_code == 410

    # Session minting moved into issue_session_or_challenge, so the token
    # factories are patched there, not on the admin module.
    @patch("src.services.auth.session.create_refresh_token", return_value="refresh_x")
    @patch("src.services.auth.session.create_access_token", return_value="access_x")
    async def test_sanitizes_bad_redirect_to_default(self, mock_access, mock_refresh, token_user, learner_user, db):
        """An older token might have an unvalidated redirect_to. Consume must not honor an absolute URL."""
        with patch("src.security.auth.decode_jwt") as mock_decode:
            mock_decode.return_value = {
                "sub": learner_user.email,
                "purpose": "magic_link",
                "type": "access",
                "jti": "test-jti",
                "exp": 4102444800,
                "org_id": token_user.org_id,
                "redirect_to": "https://evil.com/phish",
            }
            _user, _a, _r, redirect, _mfa = await consume_magic_link_token(
                token="t", db_session=db,
            )
        assert redirect is None  # falls through to "/" in the router


class TestLegacyConsumeForwarding:
    """Links in the older API form are forwarded, unspent, to the redeeming page."""

    def _link(self, org_id, **extra):
        from datetime import timedelta
        from src.security.auth import create_access_token

        data = {"sub": "a@b.co", "purpose": "magic_link", "org_id": org_id, "jti": "j", **extra}
        return create_access_token(data=data, expires_delta=timedelta(minutes=5))

    @patch("src.services.admin.admin.get_org_signup_base_url", new_callable=AsyncMock, return_value="https://academy.example.com")
    async def test_forwards_to_org_site_with_redirect(self, mock_base, token_user, mock_request, db):
        from src.services.admin.admin import magic_link_landing_url_for_token

        token = self._link(token_user.org_id, redirect_to="/course/x")
        url = await magic_link_landing_url_for_token(token, "ignored-slug", mock_request, db)
        assert url == f"https://academy.example.com/auth/magic?token={token}&next=%2Fcourse%2Fx"
        assert mock_base.call_args.kwargs["org_id"] == token_user.org_id

    @patch("src.services.admin.admin.get_org_signup_base_url", new_callable=AsyncMock, return_value="https://academy.example.com")
    async def test_drops_unsafe_redirect(self, _base, token_user, mock_request, db):
        from src.services.admin.admin import magic_link_landing_url_for_token

        token = self._link(token_user.org_id, redirect_to="https://evil.example/x")
        url = await magic_link_landing_url_for_token(token, "x", mock_request, db)
        assert "next=" not in url

    @patch("src.services.admin.admin.get_org_signup_base_url", new_callable=AsyncMock, return_value="https://academy.example.com")
    async def test_unverifiable_token_uses_url_slug(self, mock_base, org, mock_request, db):
        from src.services.admin.admin import magic_link_landing_url_for_token

        url = await magic_link_landing_url_for_token("garbage", org.slug, mock_request, db)
        assert url == "https://academy.example.com/auth/magic?token=garbage"
        assert mock_base.call_args.kwargs["org_id"] == org.id

    @patch("src.services.email.utils.get_platform_base_url", return_value="https://platform.example.com")
    async def test_unknown_org_lands_on_the_platform(self, _platform, mock_request, db):
        from src.services.admin.admin import magic_link_landing_url_for_token

        url = await magic_link_landing_url_for_token("garbage", "no-such-org", mock_request, db)
        assert url == "https://platform.example.com/auth/magic?token=garbage"

    @patch("src.services.email.utils.get_platform_base_url", return_value="https://platform.example.com")
    async def test_valid_link_never_borrows_the_url_slug(self, _platform, org, mock_request, db):
        # A link whose org is gone must not be sent to whichever org the URL names.
        from src.services.admin.admin import magic_link_landing_url_for_token

        token = self._link(987654)
        url = await magic_link_landing_url_for_token(token, org.slug, mock_request, db)
        assert url.startswith("https://platform.example.com/auth/magic?token=")


# ── Bulk enroll tests ───────────────────────────────────────────────────────


class TestBulkEnroll:

    async def test_enrolls_members(self, token_user, user, second_user, course, mock_request, db, mock_admin_side_effects):
        result = await bulk_enroll_users(
            token_user=token_user,
            course_uuid=course.course_uuid,
            user_ids=[user.id, second_user.id],
            request=mock_request,
            db_session=db,
        )
        assert sorted(result["enrolled"]) == sorted([user.id, second_user.id])
        assert result["already_enrolled"] == []
        assert result["skipped"] == []

        runs = (await db.execute(
            select(TrailRun).where(TrailRun.course_id == course.id)
        )).scalars().all()
        assert len(runs) == 2

    async def test_already_enrolled_filtered(self, token_user, user, course, mock_request, db, mock_admin_side_effects):
        # First enroll
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id], request=mock_request, db_session=db,
        )
        # Second enroll should be flagged as already_enrolled
        result = await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id], request=mock_request, db_session=db,
        )
        assert result["enrolled"] == []
        assert result["already_enrolled"] == [user.id]

    async def test_reuses_an_existing_trail(self, token_user, user, course, mock_request, db, mock_admin_side_effects):
        from src.services.trail.trail import get_or_create_trail

        trail = await get_or_create_trail(db, token_user.org_id, user.id)
        result = await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id], request=mock_request, db_session=db,
        )
        assert result["enrolled"] == [user.id]
        run = (await db.execute(select(TrailRun).where(TrailRun.course_id == course.id))).scalars().one()
        assert run.trail_id == trail.id

    async def test_non_member_skipped(self, token_user, course, mock_request, db, mock_admin_side_effects):
        result = await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[9999], request=mock_request, db_session=db,
        )
        assert result["skipped"] == [9999]
        assert result["enrolled"] == []

    async def test_course_not_found(self, token_user, user, mock_request, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await bulk_enroll_users(
                token_user=token_user, course_uuid="nope",
                user_ids=[user.id], request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 404

    async def test_mixed_results(self, token_user, user, second_user, course, mock_request, db, mock_admin_side_effects):
        # Pre-enroll user
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id], request=mock_request, db_session=db,
        )
        # Now mixed bulk: user (already), second_user (new), 9999 (skipped)
        result = await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id, second_user.id, 9999],
            request=mock_request, db_session=db,
        )
        assert result["enrolled"] == [second_user.id]
        assert result["already_enrolled"] == [user.id]
        assert result["skipped"] == [9999]


# ── List course enrollments tests ───────────────────────────────────────────


class TestListCourseEnrollments:

    async def test_returns_enrolled_users(self, token_user, user, second_user, course, mock_request, db, mock_admin_side_effects):
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id, second_user.id],
            request=mock_request, db_session=db,
        )
        result = await list_course_enrollments(token_user, course.course_uuid, db)
        assert len(result) == 2
        user_ids = {row["user"]["id"] for row in result}
        assert user.id in user_ids
        assert second_user.id in user_ids

    async def test_pagination(self, token_user, user, second_user, course, mock_request, db, mock_admin_side_effects):
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id, second_user.id],
            request=mock_request, db_session=db,
        )
        page1 = await list_course_enrollments(token_user, course.course_uuid, db, page=1, limit=1)
        page2 = await list_course_enrollments(token_user, course.course_uuid, db, page=2, limit=1)
        assert len(page1) == 1
        assert len(page2) == 1
        assert page1[0]["user"]["id"] != page2[0]["user"]["id"]

    async def test_empty_course(self, token_user, course, db):
        result = await list_course_enrollments(token_user, course.course_uuid, db)
        assert result == []


# ── Reset progress tests ────────────────────────────────────────────────────


class TestResetUserProgress:

    async def test_deletes_steps(self, token_user, user, course, activity, chapter_activity, mock_request, db, mock_admin_side_effects):
        # Enroll then complete an activity to create a step
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id], request=mock_request, db_session=db,
        )
        trailrun = (await db.execute(
            select(TrailRun).where(TrailRun.user_id == user.id)
        )).scalars().first()
        step = TrailStep(
            trailrun_id=trailrun.id,
            activity_id=activity.id,
            course_id=course.id,
            trail_id=trailrun.trail_id,
            org_id=token_user.org_id,
            complete=True,
            teacher_verified=False,
            grade="",
            user_id=user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(step)
        await db.commit()

        result = await reset_user_progress(token_user, user.id, course.course_uuid, db)
        assert result["steps_deleted"] == 1

        remaining = (await db.execute(
            select(TrailStep).where(
                TrailStep.user_id == user.id,
                TrailStep.course_id == course.id,
            )
        )).scalars().all()
        assert remaining == []

    async def test_no_progress_is_noop(self, token_user, user, course, db):
        result = await reset_user_progress(token_user, user.id, course.course_uuid, db)
        assert result["steps_deleted"] == 0

    async def test_course_not_found(self, token_user, user, db):
        with pytest.raises(HTTPException) as exc:
            await reset_user_progress(token_user, user.id, "missing", db)
        assert exc.value.status_code == 404


# ── Award / revoke certificate tests ────────────────────────────────────────


class TestAwardCertificate:

    @patch("src.services.courses.certifications.dispatch_webhooks", new_callable=AsyncMock)
    @patch("src.services.courses.certifications.track", new_callable=AsyncMock)
    async def test_awards_certificate(self, mock_track, mock_hooks, token_user, user, course, certification, mock_request, db):
        result = await award_certificate(
            token_user=token_user,
            user_id=user.id,
            course_uuid=course.course_uuid,
            request=mock_request,
            db_session=db,
        )
        assert result["user_id"] == user.id
        assert result["course_uuid"] == course.course_uuid
        assert result["user_certification_uuid"]

        cert_row = (await db.execute(
            select(CertificateUser).where(CertificateUser.user_id == user.id)
        )).scalars().first()
        assert cert_row is not None

    async def test_no_certification_configured(self, token_user, user, course, mock_request, db):
        with pytest.raises(HTTPException) as exc:
            await award_certificate(
                token_user=token_user, user_id=user.id,
                course_uuid=course.course_uuid,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 404

    @patch("src.services.courses.certifications.dispatch_webhooks", new_callable=AsyncMock)
    @patch("src.services.courses.certifications.track", new_callable=AsyncMock)
    async def test_duplicate_award_rejected(self, mock_track, mock_hooks, token_user, user, course, certification, mock_request, db):
        await award_certificate(
            token_user=token_user, user_id=user.id,
            course_uuid=course.course_uuid,
            request=mock_request, db_session=db,
        )
        with pytest.raises(HTTPException) as exc:
            await award_certificate(
                token_user=token_user, user_id=user.id,
                course_uuid=course.course_uuid,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 400

    async def test_cross_org_blocked(self, other_org_token, user, course, certification, mock_request, db):
        with pytest.raises(HTTPException) as exc:
            await award_certificate(
                token_user=other_org_token, user_id=user.id,
                course_uuid=course.course_uuid,
                request=mock_request, db_session=db,
            )
        assert exc.value.status_code == 403 or exc.value.status_code == 404


class TestRevokeCertificate:

    @patch("src.services.courses.certifications.dispatch_webhooks", new_callable=AsyncMock)
    @patch("src.services.courses.certifications.track", new_callable=AsyncMock)
    async def test_revokes(self, mock_track, mock_hooks, token_user, user, course, certification, mock_request, db, mock_admin_side_effects):
        awarded = await award_certificate(
            token_user=token_user, user_id=user.id,
            course_uuid=course.course_uuid,
            request=mock_request, db_session=db,
        )
        result = await revoke_certificate(
            token_user=token_user, user_id=user.id,
            user_certification_uuid=awarded["user_certification_uuid"],
            db_session=db,
        )
        assert result["detail"] == "Certificate revoked"
        mock_admin_side_effects["track"].assert_any_await(
            event_name="certificate_revoked",
            org_id=token_user.org_id,
            user_id=user.id,
            properties={"course_uuid": course.course_uuid},
        )

        remaining = (await db.execute(
            select(CertificateUser).where(
                CertificateUser.user_certification_uuid == awarded["user_certification_uuid"]
            )
        )).scalars().first()
        assert remaining is None

    @patch("src.services.courses.certifications.dispatch_webhooks", new_callable=AsyncMock)
    @patch("src.services.courses.certifications.track", new_callable=AsyncMock)
    async def test_revoking_announces_it_like_everywhere_else(
        self, mock_track, mock_hooks, token_user, user, course, certification, mock_request, db, mock_admin_side_effects
    ):
        awarded = await award_certificate(
            token_user=token_user, user_id=user.id,
            course_uuid=course.course_uuid,
            request=mock_request, db_session=db,
        )
        certificate_uuid = awarded["user_certification_uuid"]
        with patch("src.services.admin.admin.notify_ee_certificate_revoked") as withdrawn:
            await revoke_certificate(
                token_user=token_user, user_id=user.id,
                user_certification_uuid=certificate_uuid, db_session=db,
            )
        withdrawn.assert_called_once_with(certificate_uuid, "revoked")

        data = mock_admin_side_effects["dispatch_webhooks"].await_args.kwargs["data"]
        # The documented payload...
        assert data["user"] == {"user_uuid": user.user_uuid, "email": user.email, "username": user.username}
        assert data["course"] == {"course_uuid": course.course_uuid, "name": course.name}
        assert data["certificate"] == {"user_certification_uuid": certificate_uuid}
        assert data["reason"] == "revoked"
        # ...and the fields this endpoint has always sent.
        assert data["user_id"] == user.id
        assert data["user_certification_uuid"] == certificate_uuid
        assert data["course_uuid"] == course.course_uuid

    async def test_not_found(self, token_user, user, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await revoke_certificate(
                token_user=token_user, user_id=user.id,
                user_certification_uuid="missing", db_session=db,
            )
        assert exc.value.status_code == 404


# ── User group membership tests ─────────────────────────────────────────────


class TestUserGroupMembers:

    async def test_add_member(self, token_user, user, usergroup, db, mock_admin_side_effects):
        result = await add_usergroup_member(
            token_user, usergroup.usergroup_uuid, user.id, db
        )
        assert result["detail"] == "User added to group"

        row = (await db.execute(
            select(UserGroupUser).where(
                UserGroupUser.usergroup_id == usergroup.id,
                UserGroupUser.user_id == user.id,
            )
        )).scalars().first()
        assert row is not None

    async def test_add_duplicate_rejected(self, token_user, user, usergroup, db, mock_admin_side_effects):
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        with pytest.raises(HTTPException) as exc:
            await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        assert exc.value.status_code == 400

    async def test_remove_member(self, token_user, user, usergroup, db, mock_admin_side_effects):
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        result = await remove_usergroup_member(
            token_user, usergroup.usergroup_uuid, user.id, db
        )
        assert result["detail"] == "User removed from group"

        row = (await db.execute(
            select(UserGroupUser).where(
                UserGroupUser.usergroup_id == usergroup.id,
                UserGroupUser.user_id == user.id,
            )
        )).scalars().first()
        assert row is None

    async def test_remove_non_member_is_idempotent(self, token_user, user, usergroup, db, mock_admin_side_effects):
        # Integrations retry: removing someone who is not there is a 200.
        result = await remove_usergroup_member(
            token_user, usergroup.usergroup_uuid, user.id, db
        )
        assert result["status"] == "absent"
        mock_admin_side_effects["dispatch_webhooks"].assert_not_awaited()

    async def test_add_and_remove_use_the_membership_model(
        self, token_user, user, usergroup, db, mock_admin_side_effects
    ):
        result = await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        assert result["status"] == "added"
        row = (await db.execute(select(UserGroupUser).where(
            UserGroupUser.usergroup_id == usergroup.id, UserGroupUser.user_id == user.id,
        ))).scalars().first()
        assert row.sources == ["manual"]
        webhooks = mock_admin_side_effects["dispatch_webhooks"]
        assert webhooks.await_args.kwargs["event_name"] == "usergroup_users_added"
        result = await remove_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        assert result["status"] == "removed"
        assert webhooks.await_args.kwargs["event_name"] == "usergroup_users_removed"

    async def test_rule_member_is_kept_on_remove_and_gains_manual_on_add(
        self, token_user, user, usergroup, db, mock_admin_side_effects
    ):
        """A member through the group's rules: removal only drops the direct
        reasons (the sync would otherwise bring them back), and adding by hand
        records the manual reason without a 'joined' webhook."""
        now = str(datetime.now())
        db.add(UserGroupUser(
            usergroup_id=usergroup.id, user_id=user.id, org_id=usergroup.org_id,
            creation_date=now, update_date=now, sources=["rule"],
        ))
        await db.commit()
        webhooks = mock_admin_side_effects["dispatch_webhooks"]

        result = await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        assert result["status"] == "source_added"
        webhooks.assert_not_awaited()

        result = await remove_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        assert result["status"] == "kept"
        assert result["sources"] == ["rule"]
        webhooks.assert_not_awaited()
        row = (await db.execute(select(UserGroupUser).where(
            UserGroupUser.usergroup_id == usergroup.id, UserGroupUser.user_id == user.id,
        ))).scalars().first()
        assert row is not None and row.sources == ["rule"]

    async def test_remove_unknown_group_is_404(self, token_user, user, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await remove_usergroup_member(token_user, "usergroup_missing", user.id, db)
        assert exc.value.status_code == 404

    async def test_cross_org_group_blocked(self, token_user, user, other_org_usergroup, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await add_usergroup_member(
                token_user, other_org_usergroup.usergroup_uuid, user.id, db
            )
        assert exc.value.status_code == 404


# ── Update user profile tests ───────────────────────────────────────────────


class TestUpdateUserProfile:

    async def test_updates_fields(self, token_user, learner_user, db):
        result = await update_user_profile(
            token_user, learner_user.id,
            {"first_name": "Updated", "bio": "New bio"},
            db,
        )
        assert result.first_name == "Updated"
        assert result.bio == "New bio"

    async def test_partial_update_preserves_other_fields(self, token_user, learner_user, db):
        original_email = learner_user.email
        await update_user_profile(token_user, learner_user.id, {"first_name": "Changed"}, db)
        await db.refresh(learner_user)
        assert learner_user.first_name == "Changed"
        assert learner_user.email == original_email

    async def test_duplicate_email_rejected(self, token_user, learner_user, second_user, db):
        with pytest.raises(HTTPException) as exc:
            await update_user_profile(
                token_user, learner_user.id, {"email": second_user.email}, db
            )
        assert exc.value.status_code == 400

    async def test_duplicate_username_rejected(self, token_user, learner_user, second_user, db):
        with pytest.raises(HTTPException) as exc:
            await update_user_profile(
                token_user, learner_user.id, {"username": second_user.username}, db
            )
        assert exc.value.status_code == 400

    async def test_user_not_in_org(self, token_user, db):
        with pytest.raises(HTTPException) as exc:
            await update_user_profile(token_user, 9999, {"first_name": "X"}, db)
        assert exc.value.status_code == 404

    async def test_rejects_url_in_display_name(self, token_user, learner_user, db):
        # The admin API path must not be a way around the display-name URL guard.
        with pytest.raises(HTTPException) as exc:
            await update_user_profile(
                token_user, learner_user.id, {"username": "win money http://evil.io"}, db
            )
        assert exc.value.status_code == 400
        assert exc.value.detail["code"] == "PROFILE_FIELD_INVALID"


# ── Change user role tests ──────────────────────────────────────────────────


class TestChangeUserRole:

    async def test_changes_role(self, token_user, user, student_role, db):
        # Change a separate (non-admin) member's role; `user` stays the org admin
        # so the last-admin guard is not triggered.
        target = User(
            id=50, username="target50", first_name="T", last_name="U",
            email="target50@example.com", password="hashed", user_uuid="user_target50",
        )
        db.add(target)
        await db.commit()
        await db.refresh(target)
        db.add(UserOrganization(
            user_id=target.id, org_id=token_user.org_id, role_id=3,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        ))
        await db.commit()

        result = await change_user_role(token_user, target.id, student_role.id, db)
        assert result["role_id"] == student_role.id

        membership = (await db.execute(
            select(UserOrganization).where(
                UserOrganization.user_id == target.id,
                UserOrganization.org_id == token_user.org_id,
            )
        )).scalars().first()
        assert membership.role_id == student_role.id

    async def test_api_token_cannot_grant_admin_role(self, token_user, learner_user, admin_role, db):
        # API tokens must never be able to mint org admins/maintainers.
        with pytest.raises(HTTPException) as exc:
            await change_user_role(token_user, learner_user.id, admin_role.id, db)
        assert exc.value.status_code == 403

    async def test_role_not_found(self, token_user, learner_user, db):
        with pytest.raises(HTTPException) as exc:
            await change_user_role(token_user, learner_user.id, 9999, db)
        assert exc.value.status_code == 404

    async def test_cannot_demote_last_admin(self, org, org_admin_user, student_role, admin_role, db):
        admin_token = APITokenUser(
            id=77, user_uuid="apitoken_admin", username="api_token",
            org_id=org.id,
            rights=FULL_ADMIN_API_RIGHTS,
            token_name="Admin Token",
            created_by_user_id=org_admin_user.id,
        )
        with pytest.raises(HTTPException) as exc:
            await change_user_role(admin_token, org_admin_user.id, student_role.id, db)
        # Admin targets are refused outright, before the last-admin guard.
        assert exc.value.status_code == 403


# ── User group CRUD tests ───────────────────────────────────────────────────


class TestCreateUserGroup:

    async def test_creates_usergroup(self, token_user, db, mock_admin_side_effects):
        group = await create_usergroup(token_user, "Cohort A", "Test cohort", db)
        assert group.name == "Cohort A"
        assert group.description == "Test cohort"
        assert group.usergroup_uuid.startswith("usergroup_")


class TestDeleteUserGroup:

    async def test_deletes_usergroup_and_links(self, token_user, user, course, usergroup, db, mock_admin_side_effects):
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        await add_course_to_usergroup(token_user, usergroup.usergroup_uuid, course.course_uuid, db)

        result = await delete_usergroup(token_user, usergroup.usergroup_uuid, db)
        assert result["detail"] == "UserGroup deleted"

        assert (await db.execute(
            select(UserGroup).where(UserGroup.usergroup_uuid == usergroup.usergroup_uuid)
        )).scalars().first() is None
        assert (await db.execute(
            select(UserGroupUser).where(UserGroupUser.usergroup_id == usergroup.id)
        )).scalars().first() is None
        assert (await db.execute(
            select(UserGroupResource).where(UserGroupResource.usergroup_id == usergroup.id)
        )).scalars().first() is None

    async def test_delete_not_found(self, token_user, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await delete_usergroup(token_user, "missing", db)
        assert exc.value.status_code == 404


class TestListUserGroupMembers:

    async def test_lists_members(self, token_user, user, second_user, usergroup, db, mock_admin_side_effects):
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, second_user.id, db)
        result = await list_usergroup_members(token_user, usergroup.usergroup_uuid, db)
        assert len(result) == 2
        ids = {row["user"]["id"] for row in result}
        assert user.id in ids
        assert second_user.id in ids

    async def test_pagination(self, token_user, user, second_user, usergroup, db, mock_admin_side_effects):
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, second_user.id, db)
        page1 = await list_usergroup_members(token_user, usergroup.usergroup_uuid, db, page=1, limit=1)
        page2 = await list_usergroup_members(token_user, usergroup.usergroup_uuid, db, page=2, limit=1)
        assert len(page1) == 1
        assert len(page2) == 1

    async def test_cross_org_blocked(self, token_user, other_org_usergroup, db):
        with pytest.raises(HTTPException) as exc:
            await list_usergroup_members(token_user, other_org_usergroup.usergroup_uuid, db)
        assert exc.value.status_code == 404


class TestGetUserGroups:

    async def test_returns_user_groups(self, token_user, user, usergroup, db, mock_admin_side_effects):
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)
        result = await get_user_groups(token_user, user.id, db)
        assert len(result) == 1
        assert result[0]["usergroup"]["usergroup_uuid"] == usergroup.usergroup_uuid

    async def test_no_groups(self, token_user, user, db):
        result = await get_user_groups(token_user, user.id, db)
        assert result == []


# ── Cohort → course access tests ────────────────────────────────────────────


class TestCohortCourseAccess:

    async def test_links_course(self, token_user, course, usergroup, db, mock_admin_side_effects):
        result = await add_course_to_usergroup(
            token_user, usergroup.usergroup_uuid, course.course_uuid, db
        )
        assert result["detail"] == "Course linked to group"

        link = (await db.execute(
            select(UserGroupResource).where(
                UserGroupResource.usergroup_id == usergroup.id,
                UserGroupResource.resource_uuid == course.course_uuid,
            )
        )).scalars().first()
        assert link is not None

    async def test_duplicate_link_rejected(self, token_user, course, usergroup, db, mock_admin_side_effects):
        await add_course_to_usergroup(token_user, usergroup.usergroup_uuid, course.course_uuid, db)
        with pytest.raises(HTTPException) as exc:
            await add_course_to_usergroup(
                token_user, usergroup.usergroup_uuid, course.course_uuid, db
            )
        assert exc.value.status_code == 400

    async def test_unlinks_course(self, token_user, course, usergroup, db, mock_admin_side_effects):
        await add_course_to_usergroup(token_user, usergroup.usergroup_uuid, course.course_uuid, db)
        result = await remove_course_from_usergroup(
            token_user, usergroup.usergroup_uuid, course.course_uuid, db
        )
        assert result["detail"] == "Course unlinked from group"

        link = (await db.execute(
            select(UserGroupResource).where(
                UserGroupResource.usergroup_id == usergroup.id,
                UserGroupResource.resource_uuid == course.course_uuid,
            )
        )).scalars().first()
        assert link is None

    async def test_unlink_not_found(self, token_user, course, usergroup, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await remove_course_from_usergroup(
                token_user, usergroup.usergroup_uuid, course.course_uuid, db
            )
        assert exc.value.status_code == 404

    async def test_course_not_found(self, token_user, usergroup, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await add_course_to_usergroup(token_user, usergroup.usergroup_uuid, "missing", db)
        assert exc.value.status_code == 404


# ── Bulk unenroll tests ─────────────────────────────────────────────────────


class TestBulkUnenroll:

    async def test_unenrolls_users(self, token_user, user, second_user, course, mock_request, db, mock_admin_side_effects):
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id, second_user.id],
            request=mock_request, db_session=db,
        )
        result = await bulk_unenroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id, second_user.id], db_session=db,
        )
        assert sorted(result["unenrolled"]) == sorted([user.id, second_user.id])
        assert result["not_enrolled"] == []
        left = [
            c.kwargs["user_id"]
            for c in mock_admin_side_effects["track"].await_args_list
            if c.kwargs["event_name"] == "course_left"
        ]
        assert sorted(left) == sorted([user.id, second_user.id])

        remaining = (await db.execute(
            select(TrailRun).where(TrailRun.course_id == course.id)
        )).scalars().all()
        assert remaining == []

    async def test_not_enrolled_reported(self, token_user, user, course, db, mock_admin_side_effects):
        result = await bulk_unenroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id], db_session=db,
        )
        assert result["unenrolled"] == []
        assert result["not_enrolled"] == [user.id]

    async def test_course_not_found(self, token_user, user, db, mock_admin_side_effects):
        with pytest.raises(HTTPException) as exc:
            await bulk_unenroll_users(
                token_user=token_user, course_uuid="missing",
                user_ids=[user.id], db_session=db,
            )
        assert exc.value.status_code == 404


# ── GDPR export / anonymize tests ───────────────────────────────────────────


class TestExportUserData:

    async def test_returns_full_bundle(self, token_user, user, course, usergroup, mock_request, db, mock_admin_side_effects):
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id], request=mock_request, db_session=db,
        )
        await add_usergroup_member(token_user, usergroup.usergroup_uuid, user.id, db)

        result = await export_user_data(token_user, user.id, db)
        assert result["profile"]["id"] == user.id
        assert len(result["memberships"]) == 1
        assert len(result["trails"]) == 1
        assert len(result["trail_runs"]) == 1
        assert len(result["user_groups"]) == 1
        assert "exported_at" in result

    async def test_filters_out_other_org_memberships(self, token_user, user, other_org, db):
        """User is in test org and other_org; export from test token must only return test org's membership."""
        db.add(UserOrganization(
            user_id=user.id, org_id=other_org.id, role_id=4,
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        ))
        await db.commit()

        result = await export_user_data(token_user, user.id, db)
        assert len(result["memberships"]) == 1
        assert result["memberships"][0]["org_id"] == token_user.org_id

    async def test_filters_out_other_org_certificates(self, token_user, user, other_org, db):
        """Certs in another org should not appear in this org's export."""
        # Create a course + certification + cert_user in the OTHER org
        other_course = Course(
            id=555, name="Other course", description="", public=True, published=True,
            open_to_contributors=False, org_id=other_org.id,
            course_uuid="course_other555",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(other_course)
        await db.commit()
        await db.refresh(other_course)

        other_cert = Certifications(
            id=555, certification_uuid="cert_other555",
            course_id=other_course.id, config={},
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        )
        db.add(other_cert)
        await db.commit()

        db.add(CertificateUser(
            id=555, user_id=user.id, certification_id=other_cert.id,
            user_certification_uuid="uc_other_555",
            created_at=str(datetime.now()), updated_at=str(datetime.now()),
        ))
        await db.commit()

        result = await export_user_data(token_user, user.id, db)
        assert result["certificates"] == []


class TestAnonymizeUser:

    async def test_scrubs_pii(self, token_user, learner_user, db, mock_admin_side_effects):
        original_email = learner_user.email
        result = await anonymize_user(token_user, learner_user.id, db)
        assert result["api_tokens_revoked"] == 0
        assert "deleted-user-" in result["anonymized_email"]

        await db.refresh(learner_user)
        assert learner_user.email != original_email
        assert learner_user.email == f"deleted-user-{learner_user.id}@anonymized.example.com"
        assert learner_user.first_name == "Deleted"
        assert learner_user.password == ""
        assert learner_user.email_verified is False
        assert learner_user.signup_method == "anonymized"

    async def test_revokes_api_tokens(self, token_user, learner_user, db, mock_admin_side_effects):
        api_token = APIToken(
            id=500,
            name="User's token",
            token_uuid="apitoken_user_500",
            token_prefix="lh_user500",
            token_hash="abc" * 20,
            org_id=token_user.org_id,
            created_by_user_id=learner_user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
            is_active=True,
        )
        db.add(api_token)
        await db.commit()

        result = await anonymize_user(token_user, learner_user.id, db)
        assert result["api_tokens_revoked"] == 1

        remaining = (await db.execute(
            select(APIToken).where(APIToken.created_by_user_id == learner_user.id)
        )).scalars().all()
        assert remaining == []

    async def test_does_not_revoke_other_org_api_tokens(self, token_user, learner_user, other_org, db, mock_admin_side_effects):
        """Anonymize in org A must NOT delete the user's API tokens in org B."""
        other_org_token = APIToken(
            id=600,
            name="Other org token",
            token_uuid="apitoken_user_600",
            token_prefix="lh_user600",
            token_hash="def" * 20,
            org_id=other_org.id,
            created_by_user_id=learner_user.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
            is_active=True,
        )
        db.add(other_org_token)
        await db.commit()

        result = await anonymize_user(token_user, learner_user.id, db)
        assert result["api_tokens_revoked"] == 0

        remaining = (await db.execute(
            select(APIToken).where(APIToken.org_id == other_org.id)
        )).scalars().all()
        assert len(remaining) == 1


# ── Course analytics tests ──────────────────────────────────────────────────


class TestCourseAnalytics:

    async def test_empty_course(self, token_user, course, db):
        result = await get_course_analytics(token_user, course.course_uuid, db)
        assert result["course_uuid"] == course.course_uuid
        assert result["enrollment_count"] == 0
        assert result["completed_count"] == 0
        assert result["average_completion_percentage"] == 0.0
        assert result["certificate_count"] == 0

    async def test_with_enrollments(self, token_user, user, second_user, course, chapter_activity, mock_request, db, mock_admin_side_effects):
        await bulk_enroll_users(
            token_user=token_user, course_uuid=course.course_uuid,
            user_ids=[user.id, second_user.id],
            request=mock_request, db_session=db,
        )
        result = await get_course_analytics(token_user, course.course_uuid, db)
        assert result["enrollment_count"] == 2
        assert result["in_progress_count"] == 2
        assert result["total_activities"] == 1

    async def test_course_not_found(self, token_user, db):
        with pytest.raises(HTTPException) as exc:
            await get_course_analytics(token_user, "missing", db)
        assert exc.value.status_code == 404


# ── API sweep: lookups, profile edits and the webhooks admin calls fire ────


def _events(mock_dispatch) -> list:
    return [c.kwargs["event_name"] for c in mock_dispatch.await_args_list]


class TestEmailCaseInsensitivity:

    async def test_lookup_by_email_ignores_case(self, token_user, learner_user, db):
        found = await get_user_by_email(token_user, "  LEARNER@Example.com ", db)
        assert found.id == learner_user.id

    async def test_profile_edit_refuses_another_users_address_in_other_case(
        self, token_user, learner_user, second_user, db
    ):
        with pytest.raises(HTTPException) as exc:
            await update_user_profile(token_user, second_user.id, {"email": "Learner@EXAMPLE.com"}, db)
        assert exc.value.status_code == 400
        assert exc.value.detail == "Email already in use"

    async def test_profile_edit_may_change_the_case_of_its_own_address(self, token_user, second_user, db):
        result = await update_user_profile(token_user, second_user.id, {"email": "Bob@Example.com"}, db)
        assert result.email == "Bob@Example.com"


class TestAdminProgressWebhooks:
    """Progress driven through the Admin API fires the same webhooks as the app."""

    async def test_enroll_fires_course_enrolled(
        self, token_user, learner_user, course, db, mock_request, mock_admin_side_effects
    ):
        await enroll_user(mock_request, token_user, learner_user.id, course.course_uuid, db)

        dispatch = mock_admin_side_effects["dispatch_webhooks"]
        dispatch.assert_awaited_once_with(
            event_name="course_enrolled",
            org_id=course.org_id,
            data={
                "user": {"user_uuid": learner_user.user_uuid, "email": learner_user.email, "username": learner_user.username},
                "course": {"course_uuid": course.course_uuid, "name": course.name},
            },
        )

    async def test_bulk_enroll_fires_one_event_per_new_enrollment(
        self, token_user, learner_user, second_user, course, db, mock_request, mock_admin_side_effects
    ):
        await enroll_user(mock_request, token_user, learner_user.id, course.course_uuid, db)
        dispatch = mock_admin_side_effects["dispatch_webhooks"]
        dispatch.reset_mock()

        result = await bulk_enroll_users(
            token_user, course.course_uuid, [learner_user.id, second_user.id, 4242], mock_request, db
        )

        assert result["enrolled"] == [second_user.id]
        assert _events(dispatch) == ["course_enrolled"]
        assert dispatch.await_args.kwargs["data"]["user"]["user_uuid"] == second_user.user_uuid

    async def test_completing_the_last_activity_fires_activity_then_course_completed(
        self, token_user, learner_user, course, activity, chapter_activity, db, mock_request, mock_admin_side_effects
    ):
        with patch(
            "src.services.admin.admin.check_course_completion_and_create_certificate",
            new_callable=AsyncMock, return_value=False,
        ), patch(
            "src.services.admin.admin.is_course_fully_completed", new_callable=AsyncMock, return_value=True,
        ):
            await complete_activity(mock_request, token_user, learner_user.id, activity.activity_uuid, db)
            dispatch = mock_admin_side_effects["dispatch_webhooks"]
            assert _events(dispatch) == ["activity_completed", "course_completed"]
            assert dispatch.await_args_list[0].kwargs["data"]["activity"] == {
                "activity_uuid": activity.activity_uuid,
                "activity_type": activity.activity_type,
            }

            # Marking it done again announces nothing new.
            dispatch.reset_mock()
            again = await complete_activity(mock_request, token_user, learner_user.id, activity.activity_uuid, db)
            assert again["is_new_completion"] is False
            dispatch.assert_not_awaited()

    async def test_complete_course_fires_course_completed_once(
        self, token_user, learner_user, course, activity, chapter_activity, db, mock_request, mock_admin_side_effects
    ):
        with patch(
            "src.services.admin.admin.check_course_completion_and_create_certificate",
            new_callable=AsyncMock, return_value=False,
        ), patch(
            "src.services.admin.admin.is_course_fully_completed", new_callable=AsyncMock, return_value=True,
        ):
            await complete_course(mock_request, token_user, learner_user.id, course.course_uuid, db)
            dispatch = mock_admin_side_effects["dispatch_webhooks"]
            assert _events(dispatch) == ["course_completed"]

            dispatch.reset_mock()
            again = await complete_course(mock_request, token_user, learner_user.id, course.course_uuid, db)
            assert again["completed_count"] == 0
            dispatch.assert_not_awaited()

    async def test_role_change_fires_user_role_changed(
        self, token_user, user, second_user, student_role, db, mock_admin_side_effects
    ):
        db.add(Role(
            id=3, name="Teacher", description="", rights={}, org_id=token_user.org_id,
            role_type=RoleTypeEnum.TYPE_ORGANIZATION, role_uuid="role_teacher_3",
            creation_date=str(datetime.now()), update_date=str(datetime.now()),
        ))
        await db.commit()

        await change_user_role(token_user, second_user.id, 3, db)

        mock_admin_side_effects["dispatch_webhooks"].assert_awaited_once_with(
            event_name="user_role_changed",
            org_id=token_user.org_id,
            data={"user_id": second_user.id, "org_id": token_user.org_id, "new_role_uuid": "role_teacher_3"},
        )

    async def test_group_course_events_carry_the_group_id(
        self, token_user, usergroup, course, db, mock_admin_side_effects
    ):
        await add_course_to_usergroup(token_user, usergroup.usergroup_uuid, course.course_uuid, db)
        await remove_course_from_usergroup(token_user, usergroup.usergroup_uuid, course.course_uuid, db)

        calls = mock_admin_side_effects["dispatch_webhooks"].await_args_list
        assert [c.kwargs["event_name"] for c in calls] == ["usergroup_resources_added", "usergroup_resources_removed"]
        for c in calls:
            assert c.kwargs["data"] == {
                "usergroup_id": usergroup.id,
                "usergroup_uuid": usergroup.usergroup_uuid,
                "resource_uuids": [course.course_uuid],
            }
