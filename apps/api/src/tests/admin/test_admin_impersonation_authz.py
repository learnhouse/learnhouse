"""Authorization tests for the admin API's impersonation endpoint.

``issue_user_token`` mints an ordinary session JWT for an arbitrary member of
the token's org, so it has to be gated on the token's declared rights and must
refuse privileged targets. Otherwise any org API token, whatever it was scoped
to, could borrow the org administrator's session.
"""

from datetime import datetime

import pytest
from fastapi import HTTPException

from src.db.roles import Permission, Role
from src.db.user_organizations import UserOrganization
from src.db.users import APITokenUser, User
from src.security.auth import decode_jwt
from src.security.rbac.constants import ADMIN_ROLE_ID, MAINTAINER_ROLE_ID
from src.security.session_context import AMR_CLAIM, AUTH_METHOD_API_TOKEN, SORG_CLAIM
from src.services.admin.admin import (
    _resolve_org_slug,
    anonymize_user,
    issue_user_token,
)


MEMBER_ROLE_ID = 4


def _model_permission(**overrides) -> Permission:
    return Permission(**{**_permission(), **overrides})


def _permission(**overrides) -> dict:
    perm = {
        "action_create": False,
        "action_read": False,
        "action_update": False,
        "action_delete": False,
    }
    perm.update(overrides)
    return perm


USERS_READ_RIGHTS = {"users": _permission(action_read=True)}
# Minting a session acts as the user, which is a write on ``users``.
USERS_UPDATE_RIGHTS = {"users": _permission(action_read=True, action_update=True)}
# The leaked-integration-token shape: read on content, nothing on people.
COURSES_ONLY_RIGHTS = {
    "courses": _permission(action_read=True),
    "users": _permission(),
}


def _token(org_id: int, rights) -> APITokenUser:
    return APITokenUser(
        id=10,
        user_uuid="apitoken_authz",
        username="api_token",
        org_id=org_id,
        rights=rights,
        token_name="Reporting Token",
        created_by_user_id=1,
    )


async def _member(
    db,
    org_id: int,
    *,
    user_id: int,
    role_id: int,
    is_backoffice_staff: bool = False,
) -> User:
    u = User(
        id=user_id,
        username=f"member{user_id}",
        first_name="Mem",
        last_name="Ber",
        email=f"member{user_id}@test.com",
        password="hashed",
        user_uuid=f"user_member{user_id}",
        is_backoffice_staff=is_backoffice_staff,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(u)
    await db.commit()
    await db.refresh(u)
    db.add(UserOrganization(
        user_id=u.id,
        org_id=org_id,
        role_id=role_id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    ))
    await db.commit()
    return u


@pytest.fixture
def reader_token(org):
    return _token(org.id, USERS_UPDATE_RIGHTS)


class TestIssueUserTokenIsRightsScoped:
    @pytest.mark.parametrize(
        "rights",
        [None, {}, COURSES_ONLY_RIGHTS, USERS_READ_RIGHTS],
        ids=["no-rights", "empty", "content-only", "users-read-only"],
    )
    async def test_token_without_users_update_is_refused(self, db, org, rights):
        target = await _member(db, org.id, user_id=20, role_id=MEMBER_ROLE_ID)
        token = _token(org.id, rights)

        with pytest.raises(HTTPException) as exc:
            await issue_user_token(token, target.id, db)

        assert exc.value.status_code == 403
        assert "'update' permission for users" in str(exc.value.detail)

    async def test_rights_as_a_pydantic_model_are_honoured(self, db, org):
        target = await _member(db, org.id, user_id=21, role_id=MEMBER_ROLE_ID)

        class _Rights:
            users = _model_permission(action_update=True)

        token = _token(org.id, None)
        token.rights = _Rights()

        result = await issue_user_token(token, target.id, db)

        assert result["user_id"] == target.id

    async def test_unknown_target_is_a_404(self, db, org, reader_token):
        with pytest.raises(HTTPException) as exc:
            await issue_user_token(reader_token, 999999, db)

        assert exc.value.status_code == 404


class TestIssueUserTokenLegitimateUse:
    async def test_ordinary_member_still_gets_a_token(self, db, org, reader_token):
        target = await _member(db, org.id, user_id=23, role_id=MEMBER_ROLE_ID)

        result = await issue_user_token(reader_token, target.id, db)

        assert result["token_type"] == "bearer"
        assert result["user_id"] == target.id
        assert result["user_uuid"] == target.user_uuid
        assert result["access_token"]

    async def test_minted_session_is_marked_as_machine_issued(
        self, db, org, reader_token
    ):
        target = await _member(db, org.id, user_id=24, role_id=MEMBER_ROLE_ID)

        result = await issue_user_token(reader_token, target.id, db)
        payload = decode_jwt(result["access_token"])

        assert payload is not None
        assert payload["sub"] == target.email
        # Still a session (get_current_user rejects any other purpose), but the
        # amr claim makes an impersonated session auditable.
        assert payload["purpose"] == "session"
        assert payload[AMR_CLAIM] == AUTH_METHOD_API_TOKEN
        assert payload[SORG_CLAIM] == org.id


class TestIssueUserTokenPrivilegedTargets:
    async def test_org_admin_target_is_refused(self, db, org, reader_token):
        target = await _member(db, org.id, user_id=25, role_id=ADMIN_ROLE_ID)

        with pytest.raises(HTTPException) as exc:
            await issue_user_token(reader_token, target.id, db)

        assert exc.value.status_code == 403
        assert "Admin or Maintainer" in str(exc.value.detail)

    async def test_maintainer_target_is_refused(self, db, org, reader_token):
        target = await _member(db, org.id, user_id=26, role_id=MAINTAINER_ROLE_ID)

        with pytest.raises(HTTPException) as exc:
            await issue_user_token(reader_token, target.id, db)

        assert exc.value.status_code == 403
        assert "Admin or Maintainer" in str(exc.value.detail)

    async def test_backoffice_target_is_refused(self, db, org, reader_token):
        target = await _member(
            db, org.id, user_id=27, role_id=MEMBER_ROLE_ID, is_backoffice_staff=True
        )

        with pytest.raises(HTTPException) as exc:
            await issue_user_token(reader_token, target.id, db)

        assert exc.value.status_code == 403
        assert "backoffice" in str(exc.value.detail)


class TestIssueUserTokenCrossOrg:
    async def test_user_in_another_org_is_refused(
        self, db, org, other_org, reader_token
    ):
        outsider = await _member(
            db, other_org.id, user_id=28, role_id=MEMBER_ROLE_ID
        )

        with pytest.raises(HTTPException) as exc:
            await issue_user_token(reader_token, outsider.id, db)

        assert exc.value.status_code == 403
        assert "does not belong to this organization" in str(exc.value.detail)

    async def test_org_slug_gate_still_rejects_another_orgs_slug(
        self, db, org, other_org, reader_token
    ):
        """The endpoint's own org gate is unchanged by the rights check."""
        with pytest.raises(HTTPException) as exc:
            await _resolve_org_slug(other_org.slug, reader_token, db)

        assert exc.value.status_code == 403
        assert "does not have access to this organization" in str(exc.value.detail)


class TestAnonymizeIsRightsScoped:
    async def test_accounts_with_more_rights_than_the_token_are_kept(self, db, org):
        """A token that may only delete users cannot erase somebody who, say,
        edits courses: that cannot be undone."""
        now = str(datetime.now())
        db.add(Role(
            id=77, name="Course editor", description="", org_id=org.id, role_uuid="role_course_editor",
            rights={"courses": {**_permission(action_update=True), "action_read_own": False,
                                "action_update_own": False, "action_delete_own": False}},
            creation_date=now, update_date=now,
        ))
        await db.commit()
        target = await _member(db, org.id, user_id=40, role_id=77)
        delete_users = _permission(action_read=True, action_delete=True)

        with pytest.raises(HTTPException) as exc:
            await anonymize_user(_token(org.id, {"users": delete_users}), target.id, db)
        assert exc.value.status_code == 403
        await db.refresh(target)
        assert target.email == "member40@test.com"

        wider = {"users": delete_users, "courses": _permission(action_update=True)}
        await anonymize_user(_token(org.id, wider), target.id, db)
        await db.refresh(target)
        assert target.email.startswith("deleted-user-40@")
