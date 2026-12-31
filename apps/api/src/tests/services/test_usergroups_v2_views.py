"""User groups v2, what people see and do: the list, a group's detail and
settings, members, managers (and their boundaries), progress, the group
space, announcements, the HTTP routes, the Atlas/MCP tools, the scheduler
and the API-token scope docs.
"""

from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlmodel import select

from src.db.trail_runs import StatusEnum, TrailRun
from src.db.user_activity import UserActivityDay
from src.db.usergroup_extras import UserGroupManager, UserGroupSchedule
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import APITokenUser, AnonymousUser, InternalUser, PublicUser, User
from src.services.usergroups import codes, common, groups, progress
from src.services.usergroups.common import utcnow
from src.tests.services.test_usergroups_v2_core import NOW, members, mkgroup, mkuser


@pytest.fixture(autouse=True)
def quiet():
    """Webhooks and the usage counters (Redis) are not under test here."""
    with patch("src.services.webhooks.dispatch.dispatch_webhooks", new_callable=AsyncMock), \
         patch("src.services.users.usergroups.check_limits_with_usage", new_callable=AsyncMock), \
         patch("src.services.users.usergroups.increase_feature_usage", new_callable=AsyncMock), \
         patch("src.services.users.usergroups.decrease_feature_usage", new_callable=AsyncMock), \
         patch("src.services.users.usergroups.dispatch_webhooks", new_callable=AsyncMock):
        yield


def person(u: User) -> PublicUser:
    return PublicUser(id=u.id, username=u.username, first_name=u.first_name, last_name=u.last_name,
                      email=u.email, user_uuid=u.user_uuid)


TOKEN_RIGHTS = {"usergroups": {"action_create": True, "action_read": True, "action_update": True, "action_delete": True}}


def token(org_id=1, uid=3, rights=TOKEN_RIGHTS) -> APITokenUser:
    # id 3 is also a real person (ana): a token must never be read as her.
    return APITokenUser(id=uid, org_id=org_id, rights=rights, token_name="t", created_by_user_id=1)


@pytest.fixture
async def world(db, org, other_org, admin_user, regular_user, user_role):
    from src.db.organization_config import OrganizationConfig

    db.add(OrganizationConfig(org_id=1, config={"config_version": "2.0", "plan": "pro"}, creation_date=NOW, update_date=NOW))
    await db.commit()
    ana = await mkuser(db, 3, "ana@school.edu")
    ben = await mkuser(db, 4, "ben@school.edu")
    await mkuser(db, 5, "cleo@corp.com")
    await mkuser(db, 7, "eve@school.edu", org_id=2)
    a = await mkgroup(db, 10, "Group A", settings={"space_enabled": True})
    b = await mkgroup(db, 11, "Group B")
    child = await mkgroup(db, 12, "A child", parent_id=10)
    x = await mkgroup(db, 20, "Other org group", org_id=2)
    for uid, gid in ((4, 10), (5, 11), (5, 12), (7, 20)):
        db.add(UserGroupUser(usergroup_id=gid, user_id=uid, org_id=1 if gid != 20 else 2, sources=["manual"]))
    # Ana manages group A (and so its sub-group), nothing else.
    db.add(UserGroupManager(usergroup_id=10, user_id=3, org_id=1, can_post=True))
    db.add(UserGroupUser(usergroup_id=10, user_id=3, org_id=1, sources=["manual"]))
    await db.commit()
    return {"admin": admin_user, "regular": regular_user, "ana": person(ana), "ben": person(ben),
            "a": a, "b": b, "child": child, "x": x}


# ── list, create, detail, settings ──────────────────────────────────────


async def test_group_email_flag_needs_the_enterprise_newsletter(db):
    # In-app announcements (messaging) stay on in OSS; emailing a group and
    # manager digests go through the EE newsletter, so OSS turns email off.
    with patch("src.services.usergroups.groups.advanced_enabled", AsyncMock(return_value=True)):
        with patch("src.core.deployment_mode.get_deployment_mode", return_value="oss"):
            f = await groups.features(db, 1)
        assert f["messaging"] is True and f["email"] is False
        with patch("src.core.deployment_mode.get_deployment_mode", return_value="saas"):
            assert (await groups.features(db, 1))["email"] is True
    with patch("src.services.usergroups.groups.advanced_enabled", AsyncMock(return_value=False)), \
         patch("src.core.deployment_mode.get_deployment_mode", return_value="saas"):
        assert (await groups.features(db, 1))["email"] is False


# ── members ─────────────────────────────────────────────────────────────


async def test_members_add_schedule_expire_remove(db, world):
    admin = world["admin"]
    res = await groups.add_members(None, db, admin, 11, groups.MembersBody(user_ids=[3, 4, 7, 5], expires_at="2099-01-01"))
    assert res["added"] == [3, 4] and res["not_in_org"] == [7] and res["updated"] == [5]
    res = await groups.add_members(None, db, admin, 11, groups.MembersBody(user_ids=[1], starts_at="2099-01-01"))
    assert res["scheduled"] == [1]
    res = await groups.add_members(None, db, admin, 11, groups.MembersBody(user_ids=[3]))
    assert res["already"] == [3]
    with pytest.raises(HTTPException):
        await groups.add_members(None, db, admin, 11, groups.MembersBody(user_ids=[3], starts_at="2099-02-01", expires_at="2099-01-01"))
    listing = await groups.list_members(None, db, admin, 11, q="ana")
    assert listing["total"] == 1 and listing["items"][0]["expires_at"].startswith("2099")
    assert len(listing["scheduled"]) == 1
    assert (await groups.list_members(None, db, admin, 11, source="rule"))["total"] == 0
    upd = await groups.update_member(None, db, admin, 11, 3, groups.MemberPatchBody(expires_at="2098-01-01"))
    assert upd["expires_at"].startswith("2098")
    for uid, body in ((99, groups.MemberPatchBody()), (3, groups.MemberPatchBody(expires_at="2000-01-01"))):
        with pytest.raises(HTTPException):
            await groups.update_member(None, db, admin, 11, uid, body)
    sched = (await db.execute(select(UserGroupSchedule))).scalars().first()
    assert (await groups.cancel_schedule(None, db, admin, 11, sched.id))["ok"]
    with pytest.raises(HTTPException):
        await groups.cancel_schedule(None, db, admin, 10, sched.id)
    out = await groups.remove_members(None, db, admin, 11, [3, 99])
    assert out["removed"] == [3] and out["absent"] == [99]


# ── manager boundaries ──────────────────────────────────────────────────


# ── API tokens and people ───────────────────────────────────────────────


# ── views ───────────────────────────────────────────────────────────────


async def test_progress_csv_and_at_risk(db, world, course, activity):
    db.add(TrailRun(trail_id=1, course_id=course.id, org_id=1, user_id=4, status=StatusEnum.STATUS_COMPLETED,
                    creation_date=NOW, update_date=NOW))
    db.add(TrailRun(trail_id=1, course_id=course.id, org_id=1, user_id=3, creation_date=NOW, update_date=NOW))
    db.add(UserActivityDay(org_id=1, user_id=4, activity_date=date.today()))
    db.add(UserGroupResource(usergroup_id=10, resource_uuid="course_test", org_id=1))
    await db.commit()
    data = await progress.group_progress(None, db, world["admin"], 10)
    assert data["courses"][0]["linked"] and data["courses"][0]["completed"] == 1
    assert [r["username"] for r in data["at_risk"]] == ["u3"]
    assert data["summary"]["active_7d"] == 1 and len(data["activity"]) == progress.WEEKS
    text, name = await progress.group_progress_csv(None, db, world["admin"], 10)
    assert name == "group-a-progress.csv" and "u4" in text
    assert progress._safe("=cmd") == "'=cmd" and progress._safe("ok") == "ok"
    empty = await mkgroup(db, 40, "!!!")
    assert (await progress.compute(db, empty))["summary"]["members"] == 0
    assert (await progress.group_progress_csv(None, db, world["admin"], 40))[1] == "group-progress.csv"


# ── HTTP routes ─────────────────────────────────────────────────────────


@pytest.fixture
async def client(db, world):
    # The dependencies exactly as the router module bound them (another test
    # may reload src.core.events.database, which would make a fresh import
    # of get_db_session a different object than the one the routes use).
    from src.routers.usergroups_manage import get_current_user, get_db_session, router

    app = FastAPI()
    app.include_router(router, prefix="/u")
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: world["admin"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


# ── Atlas / MCP tools ───────────────────────────────────────────────────


# ── scheduler, scope docs ───────────────────────────────────────────────


async def test_scheduler_tick_and_digest_slot(engine):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from sqlmodel.ext.asyncio.session import AsyncSession

    from src.services.usergroups import scheduler
    from src.services.usergroups.sync import SyncStats

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    stats = SyncStats(added=1)
    with patch("src.core.events.database._async_session_factory", factory), \
         patch("src.services.usergroups.sync.sync_all", AsyncMock(return_value=stats)), \
         patch("src.core.ee_hooks.run_ee_usergroup_digests", AsyncMock(return_value=0)) as digests, \
         patch("src.core.redis.get_redis_client", return_value=None):
        await scheduler.tick(datetime(2026, 11, 9, 7, 5))  # a Monday, 7:05
        digests.assert_awaited_once()
        await scheduler.tick(datetime(2026, 11, 10, 9, 0))
    with patch("src.services.usergroups.scheduler._claim", AsyncMock(return_value=False)):
        await scheduler.tick()
    with patch("src.services.usergroups.scheduler._claim", AsyncMock(side_effect=RuntimeError("x"))):
        await scheduler.tick()
    scheduler.start_scheduler()
    await scheduler.stop_scheduler()


async def test_ee_hook_stubs_without_ee():
    from src.core import ee_hooks

    with patch.object(ee_hooks, "get_ee_hooks", return_value=None):
        assert await ee_hooks.send_ee_usergroup_email(None, 1, None, [1], "s", "t") is None
        assert await ee_hooks.send_ee_usergroup_digest(None, None) is None
        assert await ee_hooks.run_ee_usergroup_digests(None, None) == 0

    class Hooks:
        async def send_usergroup_email(self, *a):
            return {"queued": 1}

        async def send_usergroup_digest(self, *a):
            return {"sent": 1}

        async def run_usergroup_digests(self, *a):
            raise RuntimeError("down")

    with patch.object(ee_hooks, "get_ee_hooks", return_value=Hooks()):
        assert (await ee_hooks.send_ee_usergroup_email(None, 1, None, [1], "s", "t"))["queued"] == 1
        assert (await ee_hooks.send_ee_usergroup_digest(None, None))["sent"] == 1
        assert await ee_hooks.run_ee_usergroup_digests(None, None) == 0


def test_openapi_documents_the_usergroups_scope():
    from src.services.api_tokens.openapi_spec import build_api_token_openapi_spec

    spec = build_api_token_openapi_spec({"openapi": "3.1.0", "paths": {
        "/usergroups/{id}/detail": {"get": {"tags": ["usergroups"]}, "delete": {"tags": ["usergroups"]},
                                    "put": {"tags": ["usergroups"]}},
        "/x": {"get": {"tags": ["courses"]}},
    }, "components": {"schemas": {}}})
    tags = {t["name"]: t["description"] for t in spec["tags"]}
    assert "usergroups" in tags and "Pro plan" in tags["usergroups"]
    ops = spec["paths"]["/usergroups/{id}/detail"]
    assert (ops["get"]["x-learnhouse-scope"], ops["delete"]["x-learnhouse-scope"], ops["put"]["x-learnhouse-scope"]) == (
        "usergroups.read", "usergroups.delete", "usergroups.update")
    assert "x-learnhouse-scope" not in spec["paths"]["/x"]["get"]


def test_iso_and_parse_helpers():
    assert common.iso(None) is None
    assert common.parse_when(None) is None
    when = datetime(2026, 1, 1)
    assert common.parse_when(when).tzinfo is not None
    assert common.parse_when("2026-01-01T10:00:00Z").hour == 10
    with pytest.raises(HTTPException):
        common.parse_when("nope")
    assert common.actor_id(token()) == 1 and common.actor_id(AnonymousUser()) is None
    g = UserGroup(id=1, name="n", description="", org_id=1, settings={"auto_join_domains": "x"})
    assert common.group_settings(g)["auto_join_domains"] == []
    assert common.clip_ids(range(5), 2) == [0, 1]
    assert timedelta(0) == timedelta(0)


# ── edges ───────────────────────────────────────────────────────────────


async def test_live_sessions_in_access_with_fake_ee(db, world):
    from types import SimpleNamespace

    from sqlalchemy import Column, DateTime, Integer, String
    from sqlalchemy.orm import DeclarativeBase

    from src.services.usergroups import access

    class Base(DeclarativeBase):
        pass

    class LiveSession(Base):
        __tablename__ = "fake_live_session"
        id = Column(Integer, primary_key=True)
        org_id = Column(Integer)
        live_session_uuid = Column(String)
        title = Column(String)
        starts_at = Column(DateTime(timezone=True))

    class Board(Base):
        __tablename__ = "fake_board"
        id = Column(Integer, primary_key=True)
        org_id = Column(Integer)
        board_uuid = Column(String)
        name = Column(String)

    async with db.bind.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    db.add(LiveSession(org_id=1, live_session_uuid="livesession_1", title="Kickoff", starts_at=datetime(2030, 1, 1)))
    db.add(Board(org_id=1, board_uuid="board_1", name="Ideas"))
    await db.commit()
    with patch("src.core.ee_hooks.get_ee_module", return_value=SimpleNamespace(LiveSession=LiveSession, Board=Board)):
        info = await access.describe_resources(db, 1, ["livesession_1", "board_1"])
    assert info["livesession_1"]["name"] == "Kickoff" and info["livesession_1"]["starts_at"].startswith("2030")
    assert info["board_1"]["name"] == "Ideas"
    assert access.status_of(None, None, utcnow()) == "active"


async def test_history_names_single_user_and_single_group_sync(db, world):
    from src.services.usergroups.sync import sync_org

    await groups.update_member(None, db, world["admin"], 10, 4, groups.MemberPatchBody(expires_at="2099-01-01"))
    hist = await groups.history(None, db, world["admin"], 10)
    assert hist["names"].get("4")
    stats = await sync_org(db, 1, only_group_id=11)
    assert stats.groups == 1


OFF = {"smart": False, "nesting": False, "managers": False, "space": False, "messaging": False, "email": False}


async def test_groups_are_for_admins_and_say_what_is_missing(db, world):
    data = await groups.overview(None, db, world["admin"], 1)
    assert {g["name"] for g in data["items"]} == {"Group A", "Group B", "A child"} and data["can_admin"]
    assert data["features"] == OFF
    # Ana's stored manager row opens nothing here.
    for who in ("ana", "ben"):
        with pytest.raises(HTTPException) as e:
            await groups.overview(None, db, world[who], 1)
        assert e.value.status_code == 403
    assert await common.manager_can(db, world["ana"], world["a"], "members") is False
    mine = await groups.my_groups(None, db, world["ana"], 1)
    assert [g["name"] for g in mine["member_of"]] == ["Group A"] and mine["manages"] == [] and mine["features"] == OFF
    assert (await groups.membership_map(None, db, world["admin"], 1))["map"]["4"] == [10]


async def test_smart_nested_and_space_settings_are_refused(db, world):
    admin = world["admin"]
    rules = {"conditions": [{"type": "email_domain", "values": ["corp.com"]}]}
    for body in (groups.GroupCreateBody(name="S", kind="smart"), groups.GroupCreateBody(name="R", rules=rules),
                 groups.GroupCreateBody(name="N", parent_uuid="usergroup_10")):
        with pytest.raises(HTTPException) as e:
            await groups.create_group(None, db, admin, 1, body)
        assert e.value.status_code == 403 and "not available on this install" in e.value.detail
    for body in (groups.GroupSettingsBody(kind="hybrid"), groups.GroupSettingsBody(rules=rules),
                 groups.GroupSettingsBody(parent_uuid="usergroup_10"), groups.GroupSettingsBody(settings={"space_enabled": True})):
        with pytest.raises(HTTPException) as e:
            await groups.update_settings(None, db, admin, 11, body)
        assert e.value.status_code == 403
    # The rest of a group's settings work, empty rules included.
    created = await groups.create_group(None, db, admin, 1, groups.GroupCreateBody(name=" Class ", color="sky"))
    assert created["name"] == "Class" and created["kind"] == "manual" and created["features"] == OFF
    out = await groups.update_settings(None, db, admin, created["id"], groups.GroupSettingsBody(
        name="Corp", description="d", color="nope", rules={"match": "all", "conditions": []},
        settings={"auto_join_domains": ["@Corp.com"], "bogus": 1}))
    assert out["color"] is None and out["settings"]["auto_join_domains"] == ["corp.com"]
    assert set(await members(db, created["id"])) == {5}
    with pytest.raises(HTTPException):
        await groups.update_settings(None, db, admin, created["id"], groups.GroupSettingsBody(settings={"auto_join_domains": ["no dots"]}))
    with pytest.raises(HTTPException):
        await groups.update_settings(None, db, world["regular"], created["id"], groups.GroupSettingsBody(name="x"))
    hist = await groups.history(None, db, admin, created["id"])
    assert hist["total"] >= 2


async def test_a_nested_group_can_be_taken_out(db, world):
    out = await groups.update_settings(None, db, world["admin"], 12, groups.GroupSettingsBody(parent_uuid=""))
    assert out["parent"] is None and (await db.get(UserGroup, 12)).parent_id is None


async def test_person_scoped_endpoints_refuse_api_tokens(db, world):
    t = token()
    for call in (groups.my_groups(None, db, t, 1), codes.redeem(None, db, t, "AAAA-BBBB")):
        with pytest.raises(HTTPException) as e:
            await call
        assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        await groups.my_groups(None, db, AnonymousUser(), 1)
    assert e.value.status_code == 401
    assert common.person_id(InternalUser()) is None and common.person_id(None) is None
    no_rights = token(rights={"usergroups": {"action_read": False}})
    with pytest.raises(HTTPException):
        await groups.overview(None, db, no_rights, 1)


async def test_every_route_answers(client, db, world, course):
    ok = lambda r: r.status_code == 200 or pytest.fail(f"{r.request.url}: {r.status_code} {r.text}")  # noqa: E731
    ok(await client.get("/u/org/1/overview"))
    r = await client.post("/u/org/1/groups", json={"name": "Routed"})
    ok(r)
    g = r.json()
    gid = g["id"]
    ok(await client.post("/u/org/1/import/preview", json={"csv": "email\nana@school.edu\n", "usergroup_uuid": g["usergroup_uuid"]}))
    ok(await client.post("/u/org/1/import", json={"csv": "email\nana@school.edu\n", "usergroup_uuid": g["usergroup_uuid"]}))
    ok(await client.post("/u/org/1/bulk", json={"action": "add", "user_ids": [4], "usergroup_uuids": [g["usergroup_uuid"]]}))
    ok(await client.get("/u/org/1/memberships"))
    ok(await client.get("/u/org/1/members/4/groups"))
    ok(await client.get("/u/org/1/mine"))
    ok(await client.post("/u/org/1/sync"))
    ok(await client.get(f"/u/{gid}/detail"))
    ok(await client.put(f"/u/{gid}/settings", json={"description": "x"}))
    ok(await client.post(f"/u/{gid}/sync"))
    ok(await client.get(f"/u/{gid}/members"))
    ok(await client.post(f"/u/{gid}/members", json={"user_ids": [5], "starts_at": "2099-01-01"}))
    ok(await client.post(f"/u/{gid}/members/remove", json={"user_ids": [4]}))
    ok(await client.patch(f"/u/{gid}/members/3", json={"expires_at": "2099-01-01"}))
    sid = (await db.execute(select(UserGroupSchedule.id))).scalars().first()
    ok(await client.delete(f"/u/{gid}/schedules/{sid}"))
    ok(await client.get(f"/u/{gid}/access"))
    ok(await client.get(f"/u/{gid}/access/options?q=Test"))
    ok(await client.post(f"/u/{gid}/access", json={"resource_uuids": ["course_test"]}))
    ok(await client.post(f"/u/{gid}/access/remove", json={"resource_uuids": ["course_test"]}))
    code = (await client.post(f"/u/{gid}/codes", json={"label": "c"})).json()
    ok(await client.get(f"/u/{gid}/codes"))
    ok(await client.patch(f"/u/{gid}/codes/{code['id']}", json={"active": False}))
    ok(await client.get(f"/u/{gid}/progress"))
    r = await client.get(f"/u/{gid}/progress.csv")
    ok(r)
    assert r.headers["content-type"].startswith("text/csv")
    ok(await client.get(f"/u/{gid}/history"))
    c2 = (await client.post("/u/10/codes", json={})).json()
    from src.routers.usergroups_manage import get_current_user

    client._transport.app.dependency_overrides[get_current_user] = lambda: world["regular"]
    assert (await client.post("/u/join", json={"code": c2["code"]})).json()["status"] == "joined"
    for method, path in (("post", "/u/org/1/rules/preview"), ("get", "/u/org/1/rules/options"), ("get", "/u/org/1/space/10"),
                         ("post", f"/u/{gid}/managers"), ("post", f"/u/{gid}/digest"), ("get", f"/u/{gid}/announcements"),
                         ("post", f"/u/{gid}/message")):
        assert (await client.request(method, path)).status_code == 404, path


async def test_rule_members_are_kept_and_smart_groups_refuse_hand_adds(db, world):
    admin = world["admin"]
    g = await mkgroup(db, 30, "Smart", kind="smart")
    with pytest.raises(HTTPException) as e:
        await groups.add_members(None, db, admin, 30, groups.MembersBody(user_ids=[3]))
    assert e.value.status_code == 409
    db.add(UserGroupUser(usergroup_id=30, user_id=3, org_id=1, sources=["rule"]))
    await db.commit()
    out = await groups.remove_members(None, db, admin, 30, [3])
    assert out["kept"] == [{"user_id": 3, "sources": ["rule"]}]
    with pytest.raises(HTTPException) as e:
        await groups.update_member(None, db, admin, 30, 3, groups.MemberPatchBody(expires_at="2099-01-01"))
    assert e.value.status_code == 409
    assert g.kind == "smart"


async def test_manager_needs_org_membership_and_plan(db, world):
    eve = person(await db.get(User, 7))
    db.add(UserGroupManager(usergroup_id=10, user_id=7, org_id=1))
    await db.commit()
    assert await common.manager_can(db, eve, world["a"], "members") is False
    with patch("src.services.usergroups.common.advanced_enabled", AsyncMock(return_value=False)):
        assert await common.manager_can(db, world["ana"], world["a"], "members") is False
    assert await common.manager_can(db, world["ana"], world["a"], "admin") is False


# ── with smart rules, nesting and managers ──────────────────────────────


@pytest.fixture
def advanced():
    """A stand-in for the module that runs rules, nesting and managers: ana
    manages group 10 and may do everything there but post."""

    async def set_parent(_db, group, parent):
        group.parent_id = parent.id

    async def manager_can(_db, user, group, capability):
        return user.id == 3 and group.id == 10 and capability != "post"

    module = SimpleNamespace(
        validate_for_save=AsyncMock(side_effect=lambda _db, _org_id, raw: {"match": "any", "conditions": raw["conditions"]}),
        set_parent=AsyncMock(side_effect=set_parent), manager_can=manager_can,
        managed_group_ids=AsyncMock(return_value={10}), rule_members=AsyncMock(return_value=None),
        sync_nesting=AsyncMock(), refresh_ancestors=AsyncMock(), recompute_inherited=AsyncMock(return_value=(set(), set())),
    )
    with patch("src.services.usergroups.common.get_ee_module", return_value=module), \
         patch("src.core.deployment_mode.get_deployment_mode", return_value="saas"):
        yield module


async def test_a_manager_sees_only_their_groups(db, world, advanced, mock_request):
    db.add(UserGroupResource(usergroup_id=10, resource_uuid="course_a", org_id=1, creation_date=NOW, update_date=NOW))
    db.add(UserGroupUser(usergroup_id=10, user_id=5, org_id=1, sources=["inherited"]))
    await db.commit()
    seen = await groups.overview(mock_request, db, world["ana"], 1)
    assert [g["id"] for g in seen["items"]] == [10]
    advanced.managed_group_ids.return_value = set()
    with pytest.raises(HTTPException) as refused:
        await groups.overview(mock_request, db, world["ana"], 1)
    assert refused.value.status_code == 403


async def test_what_a_manager_may_do(db, world, advanced, mock_request):
    assert await common.require_group_access(mock_request, db, world["admin"], world["a"], "post") == "admin"
    assert await common.require_group_access(mock_request, db, world["ana"], world["a"], "members") == "manager"
    for who, group, capability in (("ana", "a", "post"), ("ana", "b", "view"), ("ben", "a", "view")):
        with pytest.raises(HTTPException) as refused:
            await common.require_group_access(mock_request, db, world[who], world[group], capability)
        assert refused.value.status_code == 403
    mine = await common.capabilities_for(mock_request, db, world["ana"], world["a"])
    assert mine == {"role": "manager", "members": True, "progress": True, "post": False, "admin": False}
    assert (await common.capabilities_for(mock_request, db, world["ben"], world["a"]))["role"] == "none"


async def test_without_the_module_nobody_manages(db, world, mock_request):
    assert await common.managed_group_ids(db, 3, 1) == set()
    assert await common.manager_can(db, world["ana"], world["a"], "view") is False
    with pytest.raises(HTTPException) as refused:
        await common.require_advanced(db, 1, "Smart groups")
    assert refused.value.status_code == 403


async def test_who_counts_as_an_admin(db, world, mock_request):
    assert await common.is_org_admin(mock_request, db, InternalUser(id=0), 1) is True
    await common.require_org_admin(mock_request, db, InternalUser(id=0), 1)
    assert await common.is_org_admin(mock_request, db, token(org_id=2), 1) is False
    with pytest.raises(HTTPException) as refused:
        await common.require_org_admin(mock_request, db, token(org_id=2), 1)
    assert refused.value.status_code == 403


async def test_unknown_groups_are_404(db, world):
    assert (await common.load_group_by_uuid(db, 1, "usergroup_10")).id == 10
    for lookup in (
        common.load_group(db, 999), common.load_group_by_uuid(db, 1, "usergroup_nope"),
        common.load_group_by_uuid(db, 1, "usergroup_20"),  # another org's
    ):
        with pytest.raises(HTTPException) as missing:
            await lookup
        assert missing.value.status_code == 404


async def test_a_plan_below_turns_the_advanced_parts_off(db, world, advanced):
    assert await common.advanced_enabled(db, 1) is True
    await common.require_advanced(db, 1, "Smart groups")
    refused = AsyncMock(side_effect=HTTPException(status_code=403, detail="plan"))
    with patch("src.security.features_utils.plan_check.check_org_plan", refused):
        assert await common.advanced_enabled(db, 1) is False


async def test_a_smart_nested_group_is_created_and_changed(db, world, advanced, mock_request):
    rules = {"conditions": [{"field": "email", "op": "contains", "value": "school"}]}
    made = await groups.create_group(
        mock_request, db, world["admin"], 1,
        groups.GroupCreateBody(name="Smart", kind="hybrid", rules=rules, parent_uuid="usergroup_10"),
    )
    assert made["rules"] == {"match": "any", **rules} and made["parent"]["id"] == 10
    assert set(made["types"]) == {"smart", "manual", "nested"}
    advanced.sync_nesting.assert_awaited()

    changed = await groups.update_settings(
        mock_request, db, world["admin"], made["id"],
        groups.GroupSettingsBody(kind="smart", rules=rules, parent_uuid="usergroup_11"),
    )
    assert changed["kind"] == "smart" and changed["parent"]["id"] == 11
    advanced.recompute_inherited.assert_awaited()  # the old parent loses its members


async def test_rules_add_and_remove_members(db, world, advanced):
    """Who matches joins, if proven to; who stopped matching leaves."""
    from src.services.usergroups import sync

    await mkgroup(db, 30, "Smart", kind="smart", rules={"match": "all", "conditions": [{"field": "x"}]})
    db.add(UserGroupUser(usergroup_id=30, user_id=5, org_id=1, sources=["rule"]))
    await db.commit()
    await sync.sync_org(db, 1, only_group_id=30)
    assert await members(db, 30) == {5: ["rule"]}  # rules that can't run change nothing
    advanced.rule_members.return_value = ({3, 4}, {3})
    stats = await sync.sync_org(db, 1, only_group_id=30)
    assert await members(db, 30) == {3: ["rule"]}
    assert (stats.added, stats.removed) == (1, 1)


async def test_my_groups_shows_a_manager_what_is_due_next(db, world, advanced, mock_request, course, chapter, activity):
    from src.db.courses.assignments import Assignment, GradingTypeEnum

    soon = utcnow() + timedelta(days=2)
    db.add(UserGroupResource(usergroup_id=10, resource_uuid=course.course_uuid, org_id=1, creation_date=NOW, update_date=NOW,
                             expires_at=soon + timedelta(days=5)))
    db.add(Assignment(
        title="Essay", description="", due_date=soon.isoformat(), published=True, grading_type=GradingTypeEnum.NUMERIC,
        org_id=1, course_id=course.id, chapter_id=chapter.id, activity_id=activity.id, assignment_uuid="assignment_due",
        creation_date=NOW, update_date=NOW,
    ))
    row = (await db.execute(select(UserGroupUser).where(UserGroupUser.user_id == 4, UserGroupUser.usergroup_id == 10))).scalars().one()
    row.expires_at = soon + timedelta(days=9)
    db.add(row)
    await db.commit()
    mine = await groups.my_groups(mock_request, db, world["ana"], 1)
    assert [g["id"] for g in mine["member_of"]] == [10] and mine["managed_total"] == 1
    card = mine["manages"][0]
    assert card["rights"] == {"members": True, "progress": True, "post": False}
    assert card["stats"]["members"] == 2 and card["stats"]["next_deadline"]["title"] == "Essay"
    assert await progress.next_deadline(db, world["b"], []) is None


async def test_rows_of_deleted_people_are_skipped(db, world, mock_request):
    db.add(UserGroupUser(usergroup_id=10, user_id=999, org_id=1, sources=["manual"]))
    await db.commit()
    listed = await groups.list_members(mock_request, db, world["admin"], 10)
    assert {m["id"] for m in listed["items"]} == {3, 4}
    assert {m["id"] for m in (await progress.compute(db, world["a"]))["members"]} == {3, 4}


async def test_removing_people_cancels_what_was_planned_for_them(db, world, mock_request):
    db.add(UserGroupSchedule(usergroup_id=10, user_id=4, org_id=1, status="pending", starts_at=utcnow() + timedelta(days=1)))
    await db.commit()
    out = await groups.remove_members(mock_request, db, world["admin"], 10, [4, 5])
    assert out == {"removed": [4], "kept": [], "absent": [5]}
    assert (await db.execute(select(UserGroupSchedule.status))).scalars().all() == ["cancelled"]


async def test_deleting_a_sub_group_updates_its_parent(db, world, advanced, mock_request):
    from src.services.users.usergroups import delete_usergroup_by_id

    await delete_usergroup_by_id(mock_request, db, world["admin"], 12)
    assert advanced.recompute_inherited.await_args.args[1].id == 10
    assert advanced.refresh_ancestors.await_args.args[1].id == 10


async def test_a_change_syncs_the_org_once_a_moment_later(db, engine, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from sqlmodel.ext.asyncio.session import AsyncSession

    from src.services.usergroups import scheduler, sync

    monkeypatch.setenv("TESTING", "false")
    monkeypatch.setattr(sync, "DEBOUNCE_SECONDS", 0)
    ran = AsyncMock()
    monkeypatch.setattr(sync, "sync_org", ran)
    monkeypatch.setattr("src.core.events.database._async_session_factory", async_sessionmaker(engine, class_=AsyncSession))
    sync.queue_org_sync(1)
    sync.queue_org_sync(1)
    await sync._pending[1]
    assert ran.await_count == 1 and sync._pending == {}

    client = SimpleNamespace(set=lambda *a, **k: None)  # another replica holds the lock
    with patch("src.core.redis.get_redis_client", return_value=client):
        assert await scheduler._claim("k", 10) is False


async def test_a_group_joined_twice_is_listed_once(db, world):
    db.add(UserGroupUser(usergroup_id=10, user_id=4, org_id=1, sources=["code"]))
    await db.commit()
    assert [g["id"] for g in await groups.groups_of_user(db, 1, 4)] == [10]


async def test_small_group_helpers(db, world):
    from src.services.usergroups.learning import course_progress

    assert await course_progress(db, 1, "course_unknown") == {}
    assert groups.default_expiry(None) is None and groups.default_expiry(3) > utcnow() + timedelta(days=2)


# ── tools ───────────────────────────────────────────────────────────────


async def test_tools_run_through_the_pipeline(db, world, org, course):
    from src.services.ai.tools import ToolContext, ToolRegistry, make_synthetic_request, run_tool
    from src.services.ai.tools import usergroups_plus

    reg = ToolRegistry()
    reg.register_all(usergroups_plus.SPECS)

    def ctx(approved=True, user=None):
        return ToolContext(request=make_synthetic_request(), db_session=db, user=user or world["admin"], org=org,
                           org_slug=org.slug, mode="execute", scope_key="t", surface="mcp", approved=approved)

    async def run(name, args):
        out = await run_tool(reg, name, args, ctx())
        assert out.status == "executed", (name, out.denied_code, out.reason)
        return out.result

    group = {"usergroup_uuid": "usergroup_10"}
    overview = await run("get_usergroups_overview", {})
    assert {g["name"] for g in overview["items"]} == {"Group A", "Group B", "A child"} and overview["features"] == OFF
    assert (await run("get_usergroup_progress", group))["summary"]
    assert (await run("get_usergroup_history", group))["total"] >= 0

    out = await run("update_usergroup_members", {**group, "add": ["user_5", "nobody"], "remove": ["user_4"], "expires_at": "2099-01-01"})
    assert "1 added" in out["summary"] and "1 removed" in out["summary"]
    assert out["results"]["skipped"] == [{"member": "nobody", "result": "not_a_member"}]
    await run("bulk_usergroup_members", {"action": "add", "members": ["user_3"], "usergroup_uuids": ["usergroup_12"]})
    dry = await run("import_usergroup_members", {"csv": "email\nnope@x.com\n", **group})
    assert dry["errors"] and "Dry run" in dry["summary"]
    done = await run("import_usergroup_members", {"csv": "email\nben@school.edu\n", **group, "dry_run": False})
    assert done["ok"] == 1

    out = await run("set_usergroup_access", {**group, "add": ["course_test"], "expires_at": "2099-01-01"})
    assert "1 resource(s) unlocked" in out["summary"]
    assert "1 removed" in (await run("set_usergroup_access", {**group, "remove": ["course_test"]}))["summary"]
    created = await run("manage_usergroup_join_code", {**group, "max_uses": 3})
    assert "Revoked" in (await run("manage_usergroup_join_code", {**group, "revoke_code": created["code"]["code"]}))["summary"]
    out = await run_tool(reg, "manage_usergroup_join_code", {**group, "revoke_code": "ZZZZ-ZZZZ"}, ctx())
    assert out.status != "executed"
    assert "Synced" in (await run("sync_usergroups", {}))["summary"]

    # Removals and bulk changes wait for a person's yes.
    for name, args in (("update_usergroup_members", {**group, "remove": ["user_5"]}),
                       ("bulk_usergroup_members", {"action": "remove", "members": ["user_5"], "usergroup_uuids": ["usergroup_10"]}),
                       ("set_usergroup_access", {**group, "remove": ["course_test"]})):
        pending = await run_tool(reg, name, args, ctx(approved=False))
        assert pending.denied_code == "approval_required", name
    # Members, the group's own included, have no say here.
    denied = await run_tool(reg, "get_usergroup_progress", group, ctx(user=world["ana"]))
    assert denied.status == "denied"
