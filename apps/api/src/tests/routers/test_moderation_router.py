"""Reports and blocks over HTTP (src/routers/moderation.py and
src/services/moderation/). The block effects on other features live in
src/tests/services/test_moderation_effects.py."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from src.core.events.database import get_db_session
from src.db.communities.communities import Community
from src.db.communities.discussion_comments import DiscussionComment
from src.db.communities.discussions import Discussion
from src.db.messaging import Conversation, ConversationMember, Message
from src.db.moderation import ContentReport, UserBlock
from src.db.notifications import Notification
from src.db.user_organizations import UserOrganization
from src.db.users import PublicUser, User
from src.routers.moderation import router
from src.security.api_token_utils import get_authenticated_non_api_token_user

B = "/api/v1/moderation"
NOW = "2026-12-01T10:00:00+00:00"


@pytest.fixture(autouse=True)
def _no_redis():
    with patch("src.services.security.rate_limiting.check_rate_limit", return_value=(True, 0, 0)):
        yield


class Caller:
    """Who the app authenticates as; tests switch it between requests."""

    user: PublicUser


@pytest.fixture
def caller(regular_user):
    c = Caller()
    c.user = regular_user
    return c


@pytest.fixture
def app(db, caller):
    app = FastAPI()
    app.include_router(router, prefix=B)
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_authenticated_non_api_token_user] = lambda: caller.user
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _user(db, org, uid: int, username: str, role_id: int = 4, member: bool = True) -> PublicUser:
    now = str(datetime.now())
    u = User(
        id=uid, username=username, first_name=username.title(), last_name="Test",
        email=f"{username}@test.com", password="x", user_uuid=f"user_{username}",
        avatar_image=f"{username}.png", creation_date=now, update_date=now,
    )
    db.add(u)
    if member:
        db.add(UserOrganization(user_id=uid, org_id=org.id, role_id=role_id, creation_date=now, update_date=now))
    await db.commit()
    return PublicUser(id=uid, username=username, first_name=u.first_name, last_name="Test",
                      email=u.email, user_uuid=u.user_uuid)


@pytest.fixture
async def carol(db, org, user_role):
    return await _user(db, org, 3, "carol")


@pytest.fixture
async def world(db, org, admin_user, regular_user, carol):
    """A community thread by carol with a reply by carol, and a DM between
    regular and carol with one message from carol."""
    db.add(Community(id=1, name="Club", public=True, org_id=org.id, community_uuid="community_club",
                     creation_date=NOW, update_date=NOW))
    await db.commit()
    db.add(Discussion(id=1, title="Buy cheap stuff", content='{"type":"doc","content":[{"type":"paragraph","content":[{"type":"text","text":"spam body"}]}]}',
                      label="general", community_id=1, org_id=org.id, author_id=carol.id,
                      discussion_uuid="discussion_spam", creation_date=NOW, update_date=NOW))
    await db.commit()
    db.add(DiscussionComment(id=1, discussion_id=1, author_id=carol.id, content="rude reply",
                             comment_uuid="comment_rude", creation_date=NOW, update_date=NOW))
    db.add(Conversation(id=1, conversation_uuid="conversation_dm", org_id=org.id, kind="dm",
                        dm_key=f"{regular_user.id}:{carol.id}", creation_date=NOW, update_date=NOW))
    await db.commit()
    for uid in (regular_user.id, carol.id):
        db.add(ConversationMember(conversation_id=1, user_id=uid, joined_at=NOW))
    db.add(Message(id=1, message_uuid="message_mean", conversation_id=1, org_id=org.id,
                   sender_user_id=carol.id, content="mean words", creation_date=NOW))
    await db.commit()


def _body(target_type, target_uuid, reason="spam", org_id=1, **kw):
    return {"org_id": org_id, "target_type": target_type, "target_uuid": target_uuid, "reason": reason, **kw}


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target_type,target_uuid,snapshot,context",
    [
        ("discussion", "discussion_spam", "Buy cheap stuff\n\nspam body",
         {"community_uuid": "community_club", "discussion_uuid": "discussion_spam"}),
        ("comment", "comment_rude", "rude reply",
         {"community_uuid": "community_club", "discussion_uuid": "discussion_spam"}),
        ("message", "message_mean", "mean words", {"community_uuid": None, "discussion_uuid": None}),
        ("user", "user_carol", None, {"community_uuid": None, "discussion_uuid": None}),
    ],
)
async def test_report_each_target_type(client, caller, db, world, admin_user, carol, target_type, target_uuid, snapshot, context):
    r = await client.post(f"{B}/reports", json=_body(target_type, target_uuid, details="  please look  "))
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["status"] == "open" and created["report_uuid"].startswith("report_")
    assert set(created) == {"report_uuid", "status", "creation_date"}

    row = (await db.execute(select(ContentReport))).scalars().one()
    assert row.target_user_id == carol.id
    assert row.details == "please look"
    assert row.content_snapshot == snapshot

    # Admins hear about it; carol (the reported person) never does.
    notes = (await db.execute(select(Notification))).scalars().all()
    assert [(n.user_id, n.type, n.audience) for n in notes] == [(admin_user.id, "content_reported", "admin")]
    assert notes[0].data["path"] == "/dash/users/settings/reports"
    assert notes[0].data["report_uuid"] == created["report_uuid"]

    caller.user = admin_user
    listed = (await client.get(f"{B}/reports", params={"org_id": 1})).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert item["content_snapshot"] == snapshot
    assert item["context"] == context
    assert item["reporter"] == {"user_uuid": "user_regular", "username": "regular", "first_name": "Regular",
                                "last_name": "User", "avatar_image": ""}
    assert item["target_user"]["user_uuid"] == "user_carol"
    assert item["target_user"]["avatar_image"] == "carol.png"
    assert item["report_count"] == 1
    assert item["details"] == "please look"
    assert item["resolved_at"] is None and item["resolution_note"] is None


async def test_report_is_idempotent_while_open(client, db, world):
    first = await client.post(f"{B}/reports", json=_body("comment", "comment_rude"))
    again = await client.post(f"{B}/reports", json=_body("comment", "comment_rude", reason="hate"))
    assert first.status_code == 201 and again.status_code == 200
    assert again.json() == first.json()
    assert len((await db.execute(select(ContentReport))).scalars().all()) == 1


async def test_report_again_after_it_was_closed(client, caller, db, world, admin_user, regular_user):
    first = (await client.post(f"{B}/reports", json=_body("comment", "comment_rude"))).json()
    caller.user = admin_user
    await client.put(f"{B}/reports/{first['report_uuid']}", json={"status": "dismissed"})
    caller.user = regular_user
    again = await client.post(f"{B}/reports", json=_body("comment", "comment_rude"))
    assert again.status_code == 201
    assert again.json()["report_uuid"] != first["report_uuid"]


async def test_snapshot_is_clipped(client, db, world):
    comment = await db.get(DiscussionComment, 1)
    comment.content = "x" * 5000
    db.add(comment)
    await db.commit()
    await client.post(f"{B}/reports", json=_body("comment", "comment_rude"))
    row = (await db.execute(select(ContentReport))).scalars().one()
    assert len(row.content_snapshot) == 2000 and row.content_snapshot.endswith("…")


async def test_empty_message_has_no_snapshot(client, db, world):
    msg = await db.get(Message, 1)
    msg.content = "   "
    db.add(msg)
    await db.commit()
    assert (await client.post(f"{B}/reports", json=_body("message", "message_mean"))).status_code == 201
    assert (await db.execute(select(ContentReport))).scalars().one().content_snapshot is None


@pytest.mark.parametrize(
    "target_type,target_uuid",
    [("discussion", "discussion_spam"), ("comment", "comment_rude"), ("message", "message_mean")],
)
async def test_cannot_report_own_content(client, caller, world, carol, target_type, target_uuid):
    caller.user = carol
    r = await client.post(f"{B}/reports", json=_body(target_type, target_uuid))
    assert r.status_code == 400


async def test_cannot_report_yourself(client, world):
    assert (await client.post(f"{B}/reports", json=_body("user", "user_regular"))).status_code == 400


async def test_reports_on_unseen_targets_read_as_missing(client, caller, db, org, other_org, world, admin_user, regular_user):
    # Unknown uuids of every kind.
    for target_type in ("discussion", "comment", "message", "user"):
        r = await client.post(f"{B}/reports", json=_body(target_type, "nope"))
        assert r.status_code == 404, target_type
    # Right uuid, wrong org.
    assert (await client.post(f"{B}/reports", json=_body("discussion", "discussion_spam", org_id=other_org.id))).status_code == 404
    # A message in a conversation the reporter is not part of.
    caller.user = admin_user
    assert (await client.post(f"{B}/reports", json=_body("message", "message_mean"))).status_code == 404
    # A deleted message.
    msg = await db.get(Message, 1)
    msg.deleted_at = NOW
    db.add(msg)
    await db.commit()
    caller.user = regular_user
    assert (await client.post(f"{B}/reports", json=_body("message", "message_mean"))).status_code == 404
    # A person outside the org.
    await _user(db, org, 9, "stranger", member=False)
    assert (await client.post(f"{B}/reports", json=_body("user", "user_stranger"))).status_code == 404


async def test_non_members_cannot_report(client, caller, db, org, world):
    caller.user = await _user(db, org, 8, "outsider", member=False)
    r = await client.post(f"{B}/reports", json=_body("discussion", "discussion_spam"))
    assert r.status_code == 404
    assert (await db.execute(select(ContentReport))).scalars().all() == []


async def test_report_validation(client, world):
    assert (await client.post(f"{B}/reports", json=_body("course", "x"))).status_code == 422
    assert (await client.post(f"{B}/reports", json=_body("user", "user_carol", reason="boring"))).status_code == 422
    assert (await client.post(f"{B}/reports", json=_body("user", "user_carol", details="x" * 1001))).status_code == 422


async def test_report_rate_limit(client, db, world):
    with patch("src.services.security.rate_limiting.check_rate_limit", return_value=(False, 20, 42)) as limit:
        r = await client.post(f"{B}/reports", json=_body("user", "user_carol"))
    assert r.status_code == 429
    assert r.headers["retry-after"] == "42"
    assert r.json()["detail"]["code"] == "RATE_LIMITED"
    assert limit.call_args.kwargs["key"] == "report_create:2"
    assert (await db.execute(select(ContentReport))).scalars().all() == []


async def test_repeat_report_does_not_count_toward_the_limit(client, world):
    await client.post(f"{B}/reports", json=_body("user", "user_carol"))
    with patch("src.services.security.rate_limiting.check_rate_limit", return_value=(False, 20, 42)):
        r = await client.post(f"{B}/reports", json=_body("user", "user_carol"))
    assert r.status_code == 200


async def test_maintainers_are_notified_too(client, db, org, world, admin_user):
    from src.db.roles import Role, RoleTypeEnum

    db.add(Role(id=2, name="Maintainer", org_id=org.id, role_type=RoleTypeEnum.TYPE_ORGANIZATION,
                role_uuid="role_maintainer", rights={}, creation_date=NOW, update_date=NOW))
    await db.commit()
    await _user(db, org, 5, "maint", role_id=2)
    await client.post(f"{B}/reports", json=_body("user", "user_carol"))
    recipients = {n.user_id for n in (await db.execute(select(Notification))).scalars().all()}
    assert recipients == {admin_user.id, 5}


# ---------------------------------------------------------------------------
# Review: listing
# ---------------------------------------------------------------------------


async def _report(db, uid: int, target_type="comment", target_uuid="comment_rude", status="open",
                  target_user_id=3, org_id=1) -> ContentReport:
    r = ContentReport(
        report_uuid=f"report_{org_id}_{uid}_{target_uuid}_{status}", org_id=org_id, reporter_user_id=uid,
        target_type=target_type, target_uuid=target_uuid, target_user_id=target_user_id,
        reason="spam", status=status, creation_date=NOW,
    )
    db.add(r)
    await db.commit()
    await db.refresh(r)
    return r


async def test_list_requires_an_org_admin(client, caller, world):
    assert (await client.get(f"{B}/reports", params={"org_id": 1})).status_code == 403


async def test_list_filters_counts_and_pages(client, caller, db, org, world, admin_user):
    await _user(db, org, 4, "dave")
    await _report(db, 2)                                # open, comment
    await _report(db, 4)                                # open, same comment
    await _report(db, 2, "user", "user_carol")          # open, user
    await _report(db, 4, "user", "user_carol", status="resolved")
    await _report(db, 4, "message", "message_mean", status="dismissed")
    # Another org's report never shows.
    from src.db.organizations import Organization

    db.add(Organization(id=2, name="O2", slug="o2", email="o@2.com", org_uuid="org_2",
                        creation_date=NOW, update_date=NOW))
    await db.commit()
    await _report(db, 2, org_id=2)

    caller.user = admin_user
    open_ = (await client.get(f"{B}/reports", params={"org_id": 1})).json()
    assert open_["total"] == 3
    # Newest first.
    assert [i["target_type"] for i in open_["items"]] == ["user", "comment", "comment"]
    assert [i["report_count"] for i in open_["items"]] == [1, 2, 2]

    resolved = (await client.get(f"{B}/reports", params={"org_id": 1, "status": "resolved"})).json()
    assert [i["status"] for i in resolved["items"]] == ["resolved"]
    assert resolved["items"][0]["report_count"] == 1  # the open one on the same person

    dismissed = (await client.get(f"{B}/reports", params={"org_id": 1, "status": "dismissed"})).json()
    assert dismissed["total"] == 1 and dismissed["items"][0]["report_count"] == 0

    all_ = await client.get(f"{B}/reports", params={"org_id": 1, "status": "all", "limit": 2, "page": 2})
    assert all_.json()["total"] == 5
    assert len(all_.json()["items"]) == 2

    assert (await client.get(f"{B}/reports", params={"org_id": 1, "status": "weird"})).status_code == 422
    empty = (await client.get(f"{B}/reports", params={"org_id": 1, "page": 9})).json()
    assert empty == {"items": [], "total": 3}


async def test_list_keeps_reports_about_deleted_people(client, caller, db, world, admin_user):
    await _report(db, 2, "user", "user_gone", target_user_id=None)
    caller.user = admin_user
    item = (await client.get(f"{B}/reports", params={"org_id": 1})).json()["items"][0]
    assert item["target_user"] is None


# ---------------------------------------------------------------------------
# Review: resolving
# ---------------------------------------------------------------------------


async def test_update_requires_an_org_admin(client, db, world):
    report = await _report(db, 2)
    r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved"})
    assert r.status_code == 403


async def test_update_unknown_report(client, caller, world, admin_user):
    caller.user = admin_user
    assert (await client.put(f"{B}/reports/report_nope", json={"status": "resolved"})).status_code == 404


async def test_update_validation(client, caller, db, world, admin_user):
    report = await _report(db, 2)
    caller.user = admin_user
    assert (await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "open"})).status_code == 422
    assert (await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved", "note": "x" * 1001})).status_code == 422


@pytest.mark.parametrize("status", ["resolved", "dismissed"])
async def test_closing_one_closes_open_siblings(client, caller, db, org, world, admin_user, status):
    await _user(db, org, 4, "dave")
    mine = await _report(db, 2)
    sibling = await _report(db, 4)
    already = await _report(db, 4, status="dismissed")
    other = await _report(db, 2, "user", "user_carol")

    caller.user = admin_user
    with patch("src.services.moderation.reports.audit_event") as audit:
        r = await client.put(f"{B}/reports/{mine.report_uuid}", json={"status": status, "note": "  handled  "})
    assert r.status_code == 200, r.text
    item = r.json()
    assert item["status"] == status
    assert item["resolution_note"] == "handled"
    assert item["resolved_at"]
    assert item["report_count"] == 0
    assert audit.call_args.kwargs["action"] == f"report.{status}"
    assert audit.call_args.kwargs["details"]["reports_closed"] == 2

    for r_ in (mine, sibling, already, other):
        await db.refresh(r_)
    assert (mine.status, sibling.status) == (status, status)
    assert sibling.resolved_by_user_id == admin_user.id and sibling.resolution_note == "handled"
    assert already.status == "dismissed" and already.resolved_at is None
    assert other.status == "open"

    # The comment is still there: nothing was removed.
    assert await db.get(DiscussionComment, 1) is not None


async def test_remove_discussion(client, caller, db, world, admin_user):
    report = await _report(db, 2, "discussion", "discussion_spam")
    caller.user = admin_user
    r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved", "remove_content": True})
    assert r.status_code == 200, r.text
    assert await db.get(Discussion, 1) is None
    # The snapshot survives the content.
    assert r.json()["target_type"] == "discussion"


async def test_remove_comment(client, caller, db, world, admin_user):
    report = await _report(db, 2)
    caller.user = admin_user
    r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved", "remove_content": True})
    assert r.status_code == 200, r.text
    assert (await db.execute(select(DiscussionComment).where(DiscussionComment.id == 1))).scalars().first() is None


async def test_remove_message_without_joining_the_conversation(client, caller, db, world, admin_user):
    report = await _report(db, 2, "message", "message_mean")
    caller.user = admin_user
    with patch("src.services.messaging.messaging.realtime.publish_to_users") as publish:
        r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved", "remove_content": True})
    assert r.status_code == 200, r.text
    msg = await db.get(Message, 1)
    await db.refresh(msg)
    assert msg.deleted_at is not None
    assert publish.call_args.args[2]["type"] == "message.deleted"
    # Admins were never made members of the conversation.
    members = (await db.execute(select(ConversationMember.user_id))).scalars().all()
    assert admin_user.id not in members


async def test_remove_content_already_gone(client, caller, db, world, admin_user):
    gone_discussion = await _report(db, 2, "discussion", "discussion_gone")
    gone_comment = await _report(db, 2, "comment", "comment_gone")
    gone_message = await _report(db, 2, "message", "message_gone")
    msg = await db.get(Message, 1)
    msg.deleted_at = NOW
    db.add(msg)
    await db.commit()
    deleted_message = await _report(db, 2, "message", "message_mean")
    caller.user = admin_user
    for report in (gone_discussion, gone_comment, gone_message, deleted_message):
        r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved", "remove_content": True})
        assert r.status_code == 200, (report.target_uuid, r.text)
    await db.refresh(msg)
    assert msg.deleted_at == NOW


async def test_remove_content_ignored_for_people(client, caller, db, world, admin_user, carol):
    report = await _report(db, 2, "user", "user_carol")
    caller.user = admin_user
    r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved", "remove_content": True})
    assert r.status_code == 200
    assert await db.get(User, carol.id) is not None


async def test_remove_content_permission_errors_propagate(client, caller, db, world, admin_user):
    from fastapi import HTTPException

    report = await _report(db, 2, "discussion", "discussion_spam")
    caller.user = admin_user
    with patch("src.services.communities.discussions.delete_discussion",
               new=AsyncMock(side_effect=HTTPException(status_code=403, detail="no"))):
        r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "resolved", "remove_content": True})
    assert r.status_code == 403
    await db.refresh(report)
    assert report.status == "open"


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


async def test_block_unblock_and_list(client, db, world, carol):
    r = await client.post(f"{B}/blocks", json={"user_uuid": carol.user_uuid})
    assert r.status_code == 201
    assert r.json()["user_uuid"] == carol.user_uuid and r.json()["creation_date"]
    again = await client.post(f"{B}/blocks", json={"user_uuid": carol.user_uuid})
    assert again.status_code == 200 and again.json() == r.json()

    listed = (await client.get(f"{B}/blocks")).json()
    assert listed == {"items": [{
        "user": {"user_uuid": "user_carol", "username": "carol", "first_name": "Carol",
                 "last_name": "Test", "avatar_image": "carol.png"},
        "creation_date": r.json()["creation_date"],
    }]}

    assert (await client.delete(f"{B}/blocks/{carol.user_uuid}")).status_code == 204
    assert (await client.get(f"{B}/blocks")).json() == {"items": []}
    # Unblocking someone not blocked, or unknown, is fine.
    assert (await client.delete(f"{B}/blocks/{carol.user_uuid}")).status_code == 204
    assert (await client.delete(f"{B}/blocks/user_nope")).status_code == 204


async def test_block_errors(client, world, regular_user):
    assert (await client.post(f"{B}/blocks", json={"user_uuid": regular_user.user_uuid})).status_code == 400
    assert (await client.post(f"{B}/blocks", json={"user_uuid": "user_nope"})).status_code == 404
    assert (await client.post(f"{B}/blocks", json={"user_uuid": ""})).status_code == 422


async def test_blocks_are_per_person(client, caller, db, world, admin_user, carol):
    await client.post(f"{B}/blocks", json={"user_uuid": carol.user_uuid})
    caller.user = admin_user
    assert (await client.get(f"{B}/blocks")).json() == {"items": []}


async def test_block_double_tap_race(db, world, regular_user, carol):
    """A concurrent identical block hits the unique pair: the loser returns
    the winner's block instead of failing."""
    from src.services.moderation import user_blocks

    db.add(UserBlock(blocker_user_id=regular_user.id, blocked_user_id=carol.id, creation_date=NOW))
    await db.commit()
    real_execute = db.execute
    calls = {"n": 0}

    async def first_lookup_misses(statement, *a, **kw):
        result = await real_execute(statement, *a, **kw)
        if "user_block" in str(statement) and calls["n"] == 0:
            calls["n"] += 1
            empty = await real_execute(select(UserBlock).where(UserBlock.id == -1))
            return empty
        return result

    real_commit = db.commit
    commits = {"n": 0}

    async def commit_once_fails():
        commits["n"] += 1
        if commits["n"] == 1:
            raise IntegrityError("insert", {}, Exception("duplicate"))
        await real_commit()

    with patch.object(db, "execute", new=first_lookup_misses), patch.object(db, "commit", new=commit_once_fails):
        block, created = await user_blocks.block_user(user_blocks.UserBlockCreate(user_uuid=carol.user_uuid), regular_user, db)
    assert created is False and block["creation_date"] == NOW


async def test_reports_in_communities_you_cannot_open_read_as_missing(client, db, world):
    from fastapi import HTTPException

    denied = AsyncMock(side_effect=HTTPException(status_code=403, detail="no"))
    with patch("src.services.moderation.reports.check_resource_access", new=denied):
        for target_type, target_uuid in (("discussion", "discussion_spam"), ("comment", "comment_rude")):
            r = await client.post(f"{B}/reports", json=_body(target_type, target_uuid))
            assert r.status_code == 404, target_type
    assert (await db.execute(select(ContentReport))).scalars().all() == []


async def test_admins_cannot_settle_reports_about_themselves(client, caller, db, world, admin_user):
    report = await _report(db, 2, target_type="user", target_uuid=admin_user.user_uuid, target_user_id=admin_user.id)
    caller.user = admin_user
    r = await client.put(f"{B}/reports/{report.report_uuid}", json={"status": "dismissed"})
    assert r.status_code == 403
    await db.refresh(report)
    assert report.status == "open"


async def test_review_applies_the_org_session_policy(client, caller, db, world, admin_user):
    from fastapi import HTTPException

    caller.user = admin_user
    blocked = AsyncMock(side_effect=HTTPException(status_code=403, detail="two-factor required"))
    with patch("src.services.moderation.reports.enforce_org_mfa", new=blocked):
        assert (await client.get(f"{B}/reports", params={"org_id": 1})).status_code == 403
    blocked.assert_awaited_once_with(admin_user.id, 1, db)


async def test_admins_do_not_see_reports_about_themselves(client, caller, db, world, admin_user):
    await _report(db, 2, target_type="user", target_uuid=admin_user.user_uuid, target_user_id=admin_user.id)
    about_carol = await _report(db, 2)
    caller.user = admin_user
    listed = (await client.get(f"{B}/reports", params={"org_id": 1})).json()
    assert [i["report_uuid"] for i in listed["items"]] == [about_carol.report_uuid]
    assert listed["total"] == 1
