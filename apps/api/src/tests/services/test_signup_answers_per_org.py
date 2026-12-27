"""One person in two organizations that ask the same question.

Every reader and writer of signup answers runs against that person: each
organization must see, filter on, export and change its own answer only.
"""

import csv
import io
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from src.core.events.database import get_db_session
from src.db.org_signup_answers import OrgSignupAnswers
from src.db.organization_config import OrganizationConfig
from src.db.trail_runs import TrailRun
from src.db.user_organizations import UserOrganization
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import APITokenUser, AnonymousUser, PublicUser, User, UserCreate
from src.routers.orgs.orgs import router as orgs_router
from src.security.auth import get_authenticated_user
from src.services.admin import admin as admin_api
from src.services.orgs import signup_answers as SA
from src.services.usergroups import rules
from src.tests.services.test_signup_custom_fields_flow import _signup_patches

NOW = str(datetime.now())
UID = 50
RIGHTS = {
    bucket: {f"action_{a}": True for a in ("create", "read", "update", "delete")}
    for bucket in ("users", "courses", "usergroups")
}
FIRST, SECOND = {"team": "Nurses"}, {"team": "Pilots", "badge": "7"}


async def declare(db, org_id, *keys, **options):
    config = {"config_version": "2.0", "customization": {"signup_fields": {
        "fields": [{"key": k, "label": k, "type": "text", **options} for k in keys]}}}
    row = (await db.execute(select(OrganizationConfig).where(OrganizationConfig.org_id == org_id))).scalars().first()
    row = row or OrganizationConfig(org_id=org_id, config={})
    row.config = config
    db.add(row)
    await db.commit()


async def join(db, org_id, user_id=UID, role_id=4):
    db.add(UserOrganization(user_id=user_id, org_id=org_id, role_id=role_id, creation_date=NOW, update_date=NOW))
    await db.commit()


async def leave(db, org_id, user_id=UID):
    row = (await db.execute(select(UserOrganization).where(
        UserOrganization.user_id == user_id, UserOrganization.org_id == org_id))).scalars().one()
    await db.delete(row)
    await db.commit()


def token(org_id):
    return APITokenUser(id=1, org_id=org_id, rights=RIGHTS, created_by_user_id=1)


@pytest.fixture
async def person(db, org, other_org, admin_user, user_role):
    """In org 1 and org 2, with a different answer to ``team`` in each. The
    account column holds a third one, which nobody may be shown."""
    db.add(User(id=UID, username="lin", first_name="Lin", last_name="Oduya", email="lin@test.com", password="x",
                user_uuid="user_lin", creation_date=NOW, update_date=NOW, email_verified=True,
                extra_metadata={"team": "Account", "badge": "0"}))
    await db.commit()
    await declare(db, 1, "team")
    await declare(db, 2, "team", "badge")
    await join(db, 1)
    await join(db, 2)
    await SA.save_answers(1, UID, FIRST, db)
    await SA.save_answers(2, UID, SECOND, db)
    await db.commit()
    return await db.get(User, UID)


@pytest.fixture
def staff():
    with patch("src.services.orgs.users.is_org_member", return_value=True), \
         patch("src.security.backoffice.is_user_backoffice_staff", return_value=False), \
         patch("src.security.org_auth.is_org_admin", return_value=True):
        yield


class TestReading:
    async def test_members_list(self, db, person, admin_user, mock_request, staff):
        from src.services.orgs.users import get_organization_users

        for org_id, expected in ((1, FIRST), (2, SECOND)):
            listed = await get_organization_users(mock_request, org_id, db, admin_user)
            assert [i.user.extra_metadata for i in listed["items"] if i.user.id == UID] == [expected]

    async def test_member_panel(self, db, person, admin_user):
        from src.services.orgs import member_panel

        for org_id, expected in ((1, FIRST), (2, SECOND)):
            membership = (await db.execute(select(UserOrganization).where(
                UserOrganization.user_id == UID, UserOrganization.org_id == org_id))).scalars().one()
            with patch.object(member_panel, "_require_panel_access", AsyncMock(return_value=(1, membership))):
                summary = await member_panel.get_member_summary(org_id, UID, admin_user, db)
            assert summary["user"]["extra_metadata"] == expected

    async def test_csv_export(self, db, person, admin_user, mock_request, staff):
        from src.services.orgs.users import export_organization_users_csv

        for org_id, expected in ((1, FIRST), (2, SECOND)):
            response = await export_organization_users_csv(mock_request, org_id, db, admin_user, search="lin@test.com")
            text = "".join([c if isinstance(c, str) else c.decode() async for c in response.body_iterator])
            (row,) = csv.DictReader(io.StringIO(text))
            assert {k: row[k] for k in expected} == expected
            assert ("badge" in row) is (org_id == 2)

    async def test_admin_api(self, db, person, course):
        db.add(UserGroup(id=9, name="g", description="", org_id=1, usergroup_uuid="ug_one"))
        db.add(UserGroupUser(usergroup_id=9, user_id=UID, org_id=1))
        db.add(TrailRun(trail_id=1, course_id=course.id, org_id=1, user_id=UID, creation_date=NOW, update_date=NOW))
        await db.commit()

        for org_id, expected in ((1, FIRST), (2, SECOND)):
            found = await admin_api.get_user_by_email(token(org_id), "LIN@test.com", db)
            assert found.extra_metadata == expected
            export = await admin_api.export_user_data(token(org_id), UID, db)
            assert export["profile"]["extra_metadata"] == expected
        members = await admin_api.list_usergroup_members(token(1), "ug_one", db)
        assert members[0]["user"]["extra_metadata"] == FIRST
        enrolled = await admin_api.list_course_enrollments(token(1), course.course_uuid, db)
        assert enrolled[0]["user"]["extra_metadata"] == FIRST

        # Still enrolled after leaving, but the answers went with the membership.
        await leave(db, 1)
        enrolled = await admin_api.list_course_enrollments(token(1), course.course_uuid, db)
        assert [e["user"]["id"] for e in enrolled] == [UID]
        assert enrolled[0]["user"]["extra_metadata"] == {}

    async def test_admin_api_update_returns_own_answers(self, db, person):
        with patch.object(admin_api, "_check_token_can_edit_account", AsyncMock()):
            for org_id, expected in ((1, FIRST), (2, SECOND)):
                updated = await admin_api.update_user_profile(token(org_id), UID, {"bio": "hi"}, db)
                assert updated.extra_metadata == expected

    async def test_group_rule(self, db, person):
        async def match(org_id, key, value):
            rule = {"conditions": [{"type": "signup_field", "key": key, "value": value}]}
            return await rules.evaluate(db, org_id, rule)

        assert await match(1, "team", "nurses") == {UID}
        assert await match(2, "team", "pilots") == {UID}
        for org_id, value in ((1, "pilots"), (2, "nurses"), (1, "account"), (2, "account")):
            assert await match(org_id, "team", value) == set()
        with pytest.raises(HTTPException):  # org 1 never asked
            await match(1, "badge", "")
        await declare(db, 1, "team", "badge")  # asked now, not answered yet
        assert await match(1, "badge", "") == set()

    async def test_a_field_switched_off_is_kept_but_not_shown(self, db, person):
        await declare(db, 2, "team")
        assert await SA.get_member_answers(2, UID, db) == {"team": "Pilots"}
        assert await SA.get_stored_answers(2, db) == {UID: SECOND}
        await declare(db, 2)
        assert await SA.get_member_answers(2, UID, db) == {}


class TestWriting:
    @pytest.fixture
    async def http(self, db, person):
        app = FastAPI()
        app.include_router(orgs_router, prefix="/orgs")
        app.dependency_overrides[get_db_session] = lambda: db
        app.dependency_overrides[get_authenticated_user] = lambda: PublicUser(
            id=UID, username="lin", first_name="Lin", last_name="Oduya", email="lin@test.com", user_uuid="user_lin")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client

    async def test_answering_one_org_leaves_the_other_alone(self, db, http):
        done = await http.post("/orgs/1/signup-fields/complete", json={"team": "Surgeons"})
        assert done.json()["extra_metadata"] == {"team": "Surgeons"}
        assert await SA.get_member_answers(1, UID, db) == {"team": "Surgeons"}
        assert await SA.get_member_answers(2, UID, db) == SECOND
        account = await db.get(User, UID, populate_existing=True)
        assert account.extra_metadata == {"team": "Account", "badge": "0"}

    async def test_an_answer_elsewhere_does_not_answer_here(self, db, http):
        await declare(db, 1, "team", "badge", required=True)
        pending = await http.get("/orgs/1/signup-fields/pending")
        assert [f["key"] for f in pending.json()["fields"]] == ["badge"]
        assert (await http.get("/orgs/2/signup-fields/pending")).json()["fields"] == []
        # The form shows only the missing one: sending just that is enough.
        assert (await http.post("/orgs/1/signup-fields/complete", json={})).status_code == 400
        done = await http.post("/orgs/1/signup-fields/complete", json={"badge": "9"})
        assert done.status_code == 200
        assert await SA.get_member_answers(1, UID, db) == {**FIRST, "badge": "9"}

    async def test_removing_and_erasing(self, db, person):
        assert await SA.save_answers(2, UID, {"team": "Crew"}, db, remove=["badge", "nope"]) == {"team": "Crew"}
        await SA.delete_answers(UID, db, org_id=2)
        await db.commit()
        assert await SA.get_member_answers(2, UID, db) == {}
        assert await SA.get_member_answers(1, UID, db) == FIRST

    async def test_two_first_answers_at_once(self, db, person):
        """The other request's row lands between the read and the insert."""
        await SA.delete_answers(UID, db, org_id=1)
        await db.commit()

        class Lost:
            async def __aenter__(self):
                db.add(OrgSignupAnswers(org_id=1, user_id=UID, answers={"other": "kept"}))
                await db.commit()

            async def __aexit__(self, *_):
                db.expunge(next(o for o in db.new if isinstance(o, OrgSignupAnswers)))
                raise IntegrityError("insert", {}, Exception("duplicate key"))

        with patch.object(db, "begin_nested", Lost):
            assert await SA.save_answers(1, UID, FIRST, db) == {"other": "kept", **FIRST}
        await db.commit()
        assert await SA.get_stored_answers(1, db, [UID]) == {UID: {"other": "kept", **FIRST}}


class TestMembership:
    async def test_leaving_hides_the_answers_and_rejoining_brings_them_back(self, db, person):
        await leave(db, 1)
        assert await SA.get_answers(1, db) == {}
        assert await SA.get_member_answers(2, UID, db) == SECOND
        await join(db, 1)
        assert await SA.get_member_answers(1, UID, db) == FIRST

    async def test_invited_signup_is_unreadable_until_it_joins(self, db, person, mock_request):
        with _signup_patches():
            invited = await _invited_signup(db, mock_request, {"team": "Cooks"})
        assert await SA.get_stored_answers(1, db, [invited.id]) == {}
        await join(db, 1, invited.id)
        assert await SA.get_member_answers(1, invited.id, db) == {"team": "Cooks"}
        await join(db, 2, invited.id)
        assert await SA.get_member_answers(2, invited.id, db) == {}

    async def test_anonymizing_erases_every_orgs_answers(self, db, person):
        await leave(db, 2)  # an account in two orgs can't be erased by one
        with patch("src.services.admin.admin.dispatch_webhooks", new_callable=AsyncMock):
            await admin_api.anonymize_user(token(1), UID, db)
        assert (await db.execute(select(OrgSignupAnswers))).scalars().all() == []

    async def test_nobody_asked_for(self, db, person):
        assert await SA.get_answers(1, db, []) == {}


async def _invited_signup(db, request, answers):
    from src.services.users.users import create_user_without_org

    return await create_user_without_org(request, db, AnonymousUser(), UserCreate(
        username="invitee", first_name="Ivo", last_name="Marsh", email="ivo@test.com", password="Password123!",
        custom_fields=answers), invited_org_id=1)


def test_provisioned_metadata_as_answers():
    assert SA.answers_in_metadata({"team": "Ops", "id": 4}) == {"team": "Ops", "id": 4}
    grouped = {"id": 4, "signup_fields": {"team": "Ops"}}
    assert SA.answers_in_metadata(grouped) == {**grouped, "team": "Ops"}
