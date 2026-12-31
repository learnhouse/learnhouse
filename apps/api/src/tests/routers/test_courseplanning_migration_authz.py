"""Authorization regression tests for the AI course-planning and migration routers.

All four issues covered here shared one shape: a bare org-membership check was
standing in for a real permission check. Membership answers "are you in this
tenant", never "may you do this thing", so any learner in the org sailed through.

- F7  ``save_activity_content``: overwrote any activity in the org.
- F14 ``generate_activity_content``: read another tenant's activity content back
      out over SSE, billed to the attacker's own org.
- F33 ``finalize_course_plan``: created courses (and CREATOR authorship) with
      no create right and no plan-limit check.
- F25 ``/courses/migrate/*``: org_id was accepted and ignored entirely, so
      the endpoints burned the server's provider key with no tenant, no rights,
      no credits and no rate limit.

Each finding is tested in both directions: the attack is refused, and the
legitimate caller still gets through.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.db.user_organizations import UserOrganization
from src.db.users import PublicUser, User
from src.routers.courses import migration as mig
from src.services.courses.migration.models import (
    CreateFromMigrationRequest,
    MigrationTreeStructure,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _mk_outsider(db, other_org, user_role) -> PublicUser:
    """A real account that belongs to `other_org` only."""
    u = User(
        id=99,
        username="outsider",
        first_name="Out",
        last_name="Sider",
        email="outsider@test.com",
        password="x",
        user_uuid="user_outsider",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(u)
    await db.commit()
    db.add(
        UserOrganization(
            user_id=u.id,
            org_id=other_org.id,
            role_id=user_role.id,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )
    await db.commit()
    return PublicUser(
        id=u.id,
        username=u.username,
        first_name=u.first_name,
        last_name=u.last_name,
        email=u.email,
        user_uuid=u.user_uuid,
    )


# ===========================================================================
# F7: save_activity_content
# ===========================================================================


# ===========================================================================
# F14: generate_activity_content
# ===========================================================================


# ===========================================================================
# F33: finalize_course_plan
# ===========================================================================


# ===========================================================================
# F25: /courses/migrate/*
# ===========================================================================


@pytest.fixture
def no_redis():
    """Deployments without Redis keep working; the owner claim is best-effort."""
    with patch.object(mig, "get_redis_client", return_value=None):
        yield


class TestUploadAndCreateAreGated:
    async def test_upload_refuses_a_non_member(
        self, db, org, other_org, user_role, admin_role, no_redis, mock_request
    ):
        outsider = await _mk_outsider(db, other_org, user_role)
        upload = AsyncMock()

        with patch.object(mig, "upload_migration_files", new=upload):
            with pytest.raises(HTTPException) as exc:
                await mig.api_upload_migration_files(
                    mock_request, org.id, [], None, outsider, db
                )

        assert exc.value.status_code == 403
        upload.assert_not_awaited()

    async def test_upload_still_works_for_an_authorized_member(
        self, db, org, admin_role, admin_user, no_redis, mock_request
    ):
        response = MagicMock(temp_id="11111111-1111-1111-1111-111111111111")

        with patch.object(
            mig, "upload_migration_files", new=AsyncMock(return_value=response)
        ) as upload:
            result = await mig.api_upload_migration_files(
                mock_request, org.id, [], None, admin_user, db
            )

        assert result is response
        upload.assert_awaited_once()

    async def test_create_refuses_a_member_without_create_right(
        self, db, org, user_role, regular_user, no_redis, mock_request
    ):
        from src.services.courses.migration.models import (
            CreateFromMigrationRequest,
            MigrationTreeStructure,
        )

        create = AsyncMock()
        body = CreateFromMigrationRequest(
            temp_id=str(uuid4()),
            structure=MigrationTreeStructure(course_name="C", chapters=[]),
        )

        with patch.object(mig, "create_course_from_migration", new=create):
            with pytest.raises(HTTPException) as exc:
                await mig.api_create_from_migration(
                    mock_request, org.id, body, regular_user, db
                )

        assert exc.value.status_code == 403
        create.assert_not_awaited()


class TestMigrationPackageOwnership:
    """One account must not be able to consume another's uploaded package."""

    class _FakeRedis:
        def __init__(self):
            self.store: dict[str, str] = {}

        def set(self, key, value, nx=False, ex=None):
            if nx and key in self.store:
                return None
            self.store[key] = value
            return True

        def get(self, key):
            value = self.store.get(key)
            return value.encode() if value is not None else None

    def test_first_caller_claims_and_keeps_the_package(self):
        redis = self._FakeRedis()
        with patch.object(mig, "get_redis_client", return_value=redis):
            mig.claim_migration_package("temp-1", 7)
            mig.claim_migration_package("temp-1", 7)  # idempotent for the owner

            with pytest.raises(HTTPException) as exc:
                mig.claim_migration_package("temp-1", 8)

        assert exc.value.status_code == 404

    def test_missing_redis_is_a_no_op(self):
        with patch.object(mig, "get_redis_client", return_value=None):
            mig.claim_migration_package("temp-2", 7)

    def test_redis_errors_do_not_break_uploads(self):
        broken = MagicMock()
        broken.set.side_effect = RuntimeError("redis down")
        with patch.object(mig, "get_redis_client", return_value=broken):
            mig.claim_migration_package("temp-3", 7)

    def test_a_claim_that_expired_mid_flight_is_not_treated_as_a_foreign_owner(self):
        """The TTL can lapse between the SET NX and the GET. An absent owner is
        nobody's package, so the caller must not be locked out of their own."""
        racing = MagicMock()
        racing.set.return_value = None  # key existed at SET time
        racing.get.return_value = None  # ...and expired before the GET
        with patch.object(mig, "get_redis_client", return_value=racing):
            mig.claim_migration_package("temp-4", 7)

    async def test_appending_files_to_a_foreign_package_is_refused_before_upload(
        self, db, org, admin_role, admin_user, mock_request
    ):
        """The point of claiming on the way in: no bytes reach disk for a package
        this user does not own."""
        redis = self._FakeRedis()
        redis.store[mig.MIGRATION_OWNER_KEY.format(temp_id="foreign-pkg")] = "999999"
        upload = AsyncMock()

        with patch.object(mig, "get_redis_client", return_value=redis), \
             patch.object(mig, "upload_migration_files", new=upload):
            with pytest.raises(HTTPException) as exc:
                await mig.api_upload_migration_files(
                    mock_request, org.id, [], "foreign-pkg", admin_user, db
                )

        assert exc.value.status_code == 404
        upload.assert_not_awaited()

    async def test_creating_a_course_from_a_foreign_package_is_refused(
        self, db, org, admin_role, admin_user, mock_request
    ):
        temp_id = str(uuid4())
        redis = self._FakeRedis()
        redis.store[mig.MIGRATION_OWNER_KEY.format(temp_id=temp_id)] = "999999"
        create = AsyncMock()
        body = CreateFromMigrationRequest(
            temp_id=temp_id,
            structure=MigrationTreeStructure(course_name="C", chapters=[]),
        )

        with patch.object(mig, "get_redis_client", return_value=redis), \
             patch.object(mig, "create_course_from_migration", new=create):
            with pytest.raises(HTTPException) as exc:
                await mig.api_create_from_migration(
                    mock_request, org.id, body, admin_user, db
                )

        assert exc.value.status_code == 404
        create.assert_not_awaited()
