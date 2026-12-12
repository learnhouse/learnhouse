"""What a block changes elsewhere: community lists and search, messaging and
notifications (src/services/moderation/user_blocks.py and its callers)."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlmodel import select

from src.db.communities.communities import Community
from src.db.communities.discussion_comments import DiscussionComment
from src.db.communities.discussions import Discussion
from src.db.messaging import Conversation, Message
from src.db.moderation import UserBlock
from src.db.notifications import Notification
from src.db.user_organizations import UserOrganization
from src.db.users import AnonymousUser, PublicUser, User
from src.services.messaging import messaging as msg_svc
from src.services.moderation import user_blocks

NOW = "2026-12-01T10:00:00+00:00"


@pytest.fixture(autouse=True)
def _messaging_on():
    with patch("src.security.features_utils.resolve.get_deployment_mode", return_value="ee"), \
         patch("src.services.messaging.messaging.enforce_org_mfa", new=AsyncMock()), \
         patch("src.services.security.rate_limiting.check_rate_limit", return_value=(True, 0, 0)):
        yield


async def _user(db, org, uid: int, username: str) -> PublicUser:
    now = str(datetime.now())
    u = User(
        id=uid, username=username, first_name=username.title(), last_name="Test",
        email=f"{username}@test.com", password="x", user_uuid=f"user_{username}",
        creation_date=now, update_date=now,
    )
    db.add(u)
    db.add(UserOrganization(user_id=uid, org_id=org.id, role_id=4, creation_date=now, update_date=now))
    await db.commit()
    return PublicUser(id=uid, username=username, first_name=u.first_name, last_name="Test",
                      email=u.email, user_uuid=u.user_uuid)


@pytest.fixture
async def carol(db, org, user_role):
    return await _user(db, org, 3, "carol")


async def _block(db, blocker, blocked):
    db.add(UserBlock(blocker_user_id=blocker.id, blocked_user_id=blocked.id, creation_date=NOW))
    await db.commit()


# ---------------------------------------------------------------------------
# Communities
# ---------------------------------------------------------------------------


@pytest.fixture
async def threads(db, org, admin_user, regular_user, carol):
    db.add(Community(id=1, name="Club", public=True, org_id=org.id, community_uuid="community_club",
                     creation_date=NOW, update_date=NOW))
    await db.commit()
    rows = [
        (1, admin_user.id, True, "Pinned by admin"),
        (2, carol.id, True, "Pinned by carol"),
        (3, admin_user.id, False, "Zebra by admin"),
        (4, carol.id, False, "Zebra by carol"),
    ]
    for i, author, pinned, title in rows:
        db.add(Discussion(id=i, title=title, content="zebra body", label="general", community_id=1,
                          org_id=org.id, author_id=author, discussion_uuid=f"discussion_{i}",
                          is_pinned=pinned, creation_date=f"2026-12-0{i}", update_date=NOW))
    await db.commit()
    db.add(DiscussionComment(id=1, discussion_id=3, author_id=admin_user.id, content="by admin",
                             comment_uuid="comment_admin", creation_date="2026-12-01", update_date=NOW))
    db.add(DiscussionComment(id=2, discussion_id=3, author_id=carol.id, content="by carol",
                             comment_uuid="comment_carol", creation_date="2026-12-02", update_date=NOW))
    await db.commit()


@pytest.fixture
def open_community():
    with patch("src.services.communities.discussions.check_resource_access", new_callable=AsyncMock), \
         patch("src.services.communities.comments.check_resource_access", new_callable=AsyncMock):
        yield


async def _list(mock_request, viewer, db, **kw):
    from src.services.communities.discussions import get_discussions_by_community

    return await get_discussions_by_community(mock_request, "community_club", viewer, db, **kw)


async def _titles(mock_request, viewer, db, **kw):
    return [d.title for d in await _list(mock_request, viewer, db, **kw)]


async def test_discussion_list_hides_blocked_authors(db, threads, open_community, mock_request, regular_user, carol, admin_user):
    everything = await _titles(mock_request, regular_user, db, limit=10)
    assert set(everything) == {"Pinned by admin", "Pinned by carol", "Zebra by admin", "Zebra by carol"}

    await _block(db, regular_user, carol)
    assert await _titles(mock_request, regular_user, db, limit=10) == ["Pinned by admin", "Zebra by admin"]
    # Page two counts only the pinned threads the viewer can see.
    assert await _titles(mock_request, regular_user, db, limit=1, page=2) == ["Zebra by admin"]
    # One direction: carol still sees everything, and so does everyone else.
    assert len(await _titles(mock_request, carol, db, limit=10)) == 4
    assert len(await _titles(mock_request, admin_user, db, limit=10)) == 4
    assert len(await _titles(mock_request, AnonymousUser(), db, limit=10)) == 4


async def test_blocked_discussion_still_opens_directly(db, threads, open_community, mock_request, regular_user, carol):
    from src.services.communities.discussions import get_discussion

    await _block(db, regular_user, carol)
    detail = await get_discussion(mock_request, "discussion_4", regular_user, db)
    assert detail.title == "Zebra by carol"


async def test_comment_list_hides_blocked_authors(db, threads, open_community, mock_request, regular_user, carol):
    from src.services.communities.comments import get_comments_by_discussion

    await _block(db, regular_user, carol)
    mine = await get_comments_by_discussion(mock_request, "discussion_3", regular_user, db)
    assert [c.comment_uuid for c in mine] == ["comment_admin"]
    theirs = await get_comments_by_discussion(mock_request, "discussion_3", carol, db)
    assert [c.comment_uuid for c in theirs] == ["comment_admin", "comment_carol"]
    anon = await get_comments_by_discussion(mock_request, "discussion_3", AnonymousUser(), db)
    assert len(anon) == 2


async def test_comment_counts_leave_out_blocked_authors(db, threads, open_community, mock_request, regular_user, carol):
    from src.services.communities.comments import get_comment_count
    from src.services.communities.discussions import get_discussion

    async def counts(viewer):
        total = await get_comment_count(mock_request, "discussion_3", viewer, db)
        detail = await get_discussion(mock_request, "discussion_3", viewer, db)
        listed = {d.discussion_uuid: d.comment_count for d in await _list(mock_request, viewer, db)}
        return total, detail.comment_count, listed["discussion_3"]

    assert await counts(regular_user) == (2, 2, 2)
    await _block(db, regular_user, carol)
    # The counts match the comment list the viewer gets.
    assert await counts(regular_user) == (1, 1, 1)
    assert await counts(carol) == (2, 2, 2)
    assert await counts(AnonymousUser()) == (2, 2, 2)


async def test_search_hides_blocked_authors(db, org, threads, mock_request, regular_user, carol):
    from src.services.search.search import search_across_org

    async def titles(viewer):
        result = await search_across_org(
            request=mock_request, current_user=viewer, org_slug=org.slug,
            search_query="zebra", db_session=db, page=1, limit=20,
        )
        return sorted(d.title for d in result.discussions)

    assert len(await titles(regular_user)) == 4
    await _block(db, regular_user, carol)
    assert await titles(regular_user) == ["Pinned by admin", "Zebra by admin"]
    assert len(await titles(carol)) == 4


# ---------------------------------------------------------------------------
# Messaging
# ---------------------------------------------------------------------------


def _dm_body(org, other):
    return msg_svc.ConversationCreate(org_id=org.id, kind="dm", user_uuids=[other.user_uuid])


async def test_dm_creation_is_refused_both_ways(db, org, regular_user, carol):
    await _block(db, regular_user, carol)
    for a, b in ((regular_user, carol), (carol, regular_user)):
        with pytest.raises(HTTPException) as exc:
            await msg_svc.create_conversation(_dm_body(org, b), a, db)
        assert exc.value.status_code == 403
    assert (await db.execute(select(Conversation))).scalars().all() == []


async def test_dm_send_is_refused_both_ways_once_blocked(db, org, regular_user, carol):
    conv = await msg_svc.create_conversation(_dm_body(org, carol), regular_user, db)
    uuid = conv["conversation_uuid"]
    await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="hi"), carol, db)

    await _block(db, carol, regular_user)
    for sender in (regular_user, carol):
        with pytest.raises(HTTPException) as exc:
            await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="again"), sender, db)
        assert exc.value.status_code == 403
    # The history of a 1:1 stays as it was.
    page = await msg_svc.list_messages(uuid, regular_user, db)
    assert [m["content"] for m in page["messages"]] == ["hi"]

    # Unblocking reopens it.
    await user_blocks.unblock_user(regular_user.user_uuid, carol, db)
    _, msg, _ = await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="back"), regular_user, db)
    assert msg.content == "back"


async def test_group_history_and_search_hide_blocked_senders(db, org, admin_user, regular_user, carol):
    group = await msg_svc.create_conversation(
        msg_svc.ConversationCreate(org_id=org.id, kind="group", user_uuids=[regular_user.user_uuid, carol.user_uuid]),
        admin_user, db,
    )
    uuid = group["conversation_uuid"]
    for sender, text in ((admin_user, "lunch plans"), (carol, "lunch is lame"), (regular_user, "lunch at noon")):
        await msg_svc.send_message(uuid, msg_svc.MessageCreate(content=text), sender, db)
    # An agent's (sender-less) message is never hidden.
    db.add(Message(message_uuid="message_agent", conversation_id=group["id"], org_id=org.id,
                   sender_user_id=None, content="lunch reminder", creation_date=NOW))
    await db.commit()

    await _block(db, regular_user, carol)
    page = await msg_svc.list_messages(uuid, regular_user, db)
    contents = [m["content"] for m in page["messages"] if m["kind"] == "text"]
    assert contents == ["lunch plans", "lunch at noon", "lunch reminder"]
    found = sorted(m["content"] for m in await msg_svc.search_messages(org.id, "lunch", regular_user, db))
    assert found == ["lunch at noon", "lunch plans", "lunch reminder"]

    # Carol and the others still see the whole thread.
    assert len([m for m in (await msg_svc.list_messages(uuid, carol, db))["messages"] if m["kind"] == "text"]) == 4
    assert len(await msg_svc.search_messages(org.id, "lunch", admin_user, db)) == 4


async def test_dm_search_is_not_filtered(db, org, regular_user, carol):
    conv = await msg_svc.create_conversation(_dm_body(org, carol), regular_user, db)
    await msg_svc.send_message(conv["conversation_uuid"], msg_svc.MessageCreate(content="lunch?"), carol, db)
    await _block(db, regular_user, carol)
    assert [m["content"] for m in await msg_svc.search_messages(org.id, "lunch", regular_user, db)] == ["lunch?"]


async def test_directory_hides_both_sides_of_a_block(db, org, admin_user, regular_user, carol):
    async def people(viewer):
        return {p["user_uuid"] for p in await msg_svc.directory(org.id, "", viewer, db)}

    assert carol.user_uuid in await people(regular_user)
    await _block(db, regular_user, carol)
    assert carol.user_uuid not in await people(regular_user)
    assert regular_user.user_uuid not in await people(carol)
    assert {carol.user_uuid, regular_user.user_uuid} <= await people(admin_user)


async def test_admin_message_removal_uses_soft_delete(db, org, regular_user, carol):
    conv = await msg_svc.create_conversation(_dm_body(org, carol), regular_user, db)
    _, msg, _ = await msg_svc.send_message(conv["conversation_uuid"], msg_svc.MessageCreate(content="x"), carol, db)
    # The member path still works through the shared helper.
    assert await msg_svc.delete_message(msg.message_uuid, carol, db) == {"deleted": True}
    page = await msg_svc.list_messages(conv["conversation_uuid"], regular_user, db)
    assert page["messages"][0]["deleted"] is True


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------


async def test_notifications_from_blocked_people_are_dropped(db, org, admin_user, regular_user, carol):
    from src.services.notifications.notifications import NotificationInput, notify

    await _block(db, regular_user, carol)

    def item(user, actor):
        return NotificationInput(user_id=user.id, org_id=org.id, type="discussion_reply", title="reply",
                                 actor_id=actor.id if actor else None)

    written = await notify(db, [
        item(regular_user, carol),       # blocked: dropped
        item(admin_user, carol),         # admin did not block carol
        item(carol, regular_user),       # the block is one way
        item(regular_user, admin_user),  # someone else
        item(regular_user, None),        # a system event
    ])
    assert len(written) == 4
    rows = (await db.execute(select(Notification.user_id, Notification.actor_id))).all()
    assert sorted(rows, key=lambda r: (r[0], r[1] or 0)) == [
        (admin_user.id, carol.id),
        (regular_user.id, None),
        (regular_user.id, admin_user.id),
        (carol.id, regular_user.id),
    ]


async def test_only_blocked_notifications_write_nothing(db, org, regular_user, carol):
    from src.services.notifications.notifications import NotificationInput, notify

    await _block(db, regular_user, carol)
    written = await notify(db, [NotificationInput(user_id=regular_user.id, org_id=org.id, type="message",
                                                  title="Carol", actor_id=carol.id)])
    assert written == []


async def test_mentions_do_not_notify_a_blocker(db, org, admin_user, regular_user, carol):
    """End to end through messaging: carol's mention in a group reaches the
    inbox of everyone mentioned but the person who blocked her."""
    group = await msg_svc.create_conversation(
        msg_svc.ConversationCreate(org_id=org.id, kind="group", user_uuids=[regular_user.user_uuid, admin_user.user_uuid]),
        carol, db,
    )
    await _block(db, regular_user, carol)
    await msg_svc.send_message(
        group["conversation_uuid"], msg_svc.MessageCreate(content="hey @regular and @admin"), carol, db
    )
    notes = (await db.execute(select(Notification.user_id))).scalars().all()
    assert notes == [admin_user.id]


async def test_blocked_pairs_helper(db, regular_user, carol, admin_user):
    assert await user_blocks.blocked_pairs(set(), db) == set()
    await _block(db, regular_user, carol)
    pairs = {(regular_user.id, carol.id), (carol.id, regular_user.id), (regular_user.id, admin_user.id)}
    assert await user_blocks.blocked_pairs(pairs, db) == {(regular_user.id, carol.id)}
    assert await user_blocks.is_blocked_either_way(carol.id, regular_user.id, db)
    assert not await user_blocks.is_blocked_either_way(admin_user.id, regular_user.id, db)


async def test_blocked_dm_refuses_edits_reactions_and_typing(db, org, regular_user, carol):
    conv = await msg_svc.create_conversation(_dm_body(org, carol), regular_user, db)
    uuid = conv["conversation_uuid"]
    _, theirs, _ = await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="hi"), carol, db)
    _, mine, _ = await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="yo"), regular_user, db)

    await _block(db, carol, regular_user)
    attempts = (
        msg_svc.edit_message(mine.message_uuid, msg_svc.MessageEdit(content="edited"), regular_user, db),
        msg_svc.toggle_reaction(theirs.message_uuid, msg_svc.ReactionToggle(emoji="👍"), regular_user, db),
        msg_svc.set_typing(uuid, msg_svc.TypingUpdate(), regular_user, db),
    )
    for attempt in attempts:
        with pytest.raises(HTTPException) as exc:
            await attempt
        assert exc.value.status_code == 403
    await db.refresh(mine)
    assert mine.content == "yo"


async def test_nobody_is_put_in_a_group_across_a_block(db, org, admin_user, regular_user, carol):
    await _block(db, regular_user, carol)
    # Neither side can start a group with the other.
    for a, b in ((regular_user, carol), (carol, regular_user)):
        with pytest.raises(HTTPException) as exc:
            await msg_svc.create_conversation(
                msg_svc.ConversationCreate(org_id=org.id, kind="group", user_uuids=[b.user_uuid, admin_user.user_uuid]),
                a, db,
            )
        assert exc.value.status_code == 403
    # Or add the other to a group.
    group = await msg_svc.create_conversation(
        msg_svc.ConversationCreate(org_id=org.id, kind="group", user_uuids=[admin_user.user_uuid]), carol, db,
    )
    with pytest.raises(HTTPException) as exc:
        await msg_svc.add_members(group["conversation_uuid"], msg_svc.MembersAdd(user_uuids=[regular_user.user_uuid]), carol, db)
    assert exc.value.status_code == 403
    # Someone else still can: shared groups are allowed, the blocker just stops seeing the other.
    await msg_svc.add_members(group["conversation_uuid"], msg_svc.MembersAdd(user_uuids=[regular_user.user_uuid]), admin_user, db)


async def test_group_messages_from_blocked_people_stay_out_of_view(db, org, admin_user, regular_user, carol):
    group = await msg_svc.create_conversation(
        msg_svc.ConversationCreate(org_id=org.id, kind="group", user_uuids=[regular_user.user_uuid, carol.user_uuid]),
        admin_user, db,
    )
    uuid = group["conversation_uuid"]
    await _block(db, regular_user, carol)

    sent = []
    with patch.object(msg_svc.realtime, "publish_to_users", side_effect=lambda org_id, ids, event: sent.append((set(ids), event["type"]))):
        _, hello, _ = await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="hello"), admin_user, db)
        _, rude, _ = await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="rude"), carol, db)
        await msg_svc.edit_message(rude.message_uuid, msg_svc.MessageEdit(content="ruder"), carol, db)
        await msg_svc.toggle_reaction(hello.message_uuid, msg_svc.ReactionToggle(emoji="👎"), carol, db)
        await msg_svc.set_typing(uuid, msg_svc.TypingUpdate(), carol, db)
        await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="quoting", reply_to_uuid=rude.message_uuid), admin_user, db)
    by_carol = [ids for ids, _ in sent[1:5]]
    assert all(regular_user.id not in ids for ids in by_carol)
    assert regular_user.id in sent[0][0] and regular_user.id in sent[5][0]

    # Unread counts and the list preview skip carol for regular: the group
    # notice, "hello" and "quoting" count, "rude" does not.
    listed = {c["conversation_uuid"]: c for c in await msg_svc.list_conversations(org.id, regular_user.id, db)}
    assert listed[uuid]["unread_count"] == 3
    assert listed[uuid]["last_message"]["content"] == "quoting"
    assert (await msg_svc.unread_total(org.id, regular_user, db))["unread"] == 3

    # A quote of carol reads as empty for regular only.
    async def quoted(viewer):
        page = (await msg_svc.list_messages(uuid, viewer, db))["messages"]
        return next(m for m in page if m["content"] == "quoting")["reply_to"]["content"]

    assert await quoted(regular_user) == ""
    assert await quoted(admin_user) == "ruder"


async def test_live_quotes_of_blocked_people_have_no_text(db, org, admin_user, regular_user, carol):
    group = await msg_svc.create_conversation(
        msg_svc.ConversationCreate(org_id=org.id, kind="group", user_uuids=[regular_user.user_uuid, carol.user_uuid]),
        admin_user, db,
    )
    uuid = group["conversation_uuid"]
    _, rude, _ = await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="rude"), carol, db)
    await _block(db, regular_user, carol)

    sent = []
    with patch.object(msg_svc.realtime, "publish_to_users", side_effect=lambda org_id, ids, event: sent.append((set(ids), event))):
        _, quoting, _ = await msg_svc.send_message(uuid, msg_svc.MessageCreate(content="quoting", reply_to_uuid=rude.message_uuid), admin_user, db)
        await msg_svc.edit_message(quoting.message_uuid, msg_svc.MessageEdit(content="quoting again"), admin_user, db)
    for event_type in ("message.new", "message.updated"):
        quotes = {
            uid: event["message"]["reply_to"]["content"]
            for ids, event in sent if event["type"] == event_type for uid in ids
        }
        assert quotes == {regular_user.id: "", carol.id: "rude", admin_user.id: "rude"}, event_type
