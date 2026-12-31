"""What a block changes elsewhere: community lists and search, and
notifications (src/services/moderation/user_blocks.py and its callers)."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlmodel import select

from src.db.communities.communities import Community
from src.db.communities.discussion_comments import DiscussionComment
from src.db.communities.discussions import Discussion
from src.db.moderation import UserBlock
from src.db.notifications import Notification
from src.db.user_organizations import UserOrganization
from src.db.users import AnonymousUser, PublicUser, User
from src.services.moderation import user_blocks

NOW = "2026-12-01T10:00:00+00:00"


@pytest.fixture(autouse=True)
def _no_rate_limits():
    with patch("src.services.security.rate_limiting.check_rate_limit", return_value=(True, 0, 0)):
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


async def test_blocked_pairs_helper(db, regular_user, carol, admin_user):
    assert await user_blocks.blocked_pairs(set(), db) == set()
    await _block(db, regular_user, carol)
    pairs = {(regular_user.id, carol.id), (carol.id, regular_user.id), (regular_user.id, admin_user.id)}
    assert await user_blocks.blocked_pairs(pairs, db) == {(regular_user.id, carol.id)}
    assert await user_blocks.is_blocked_either_way(carol.id, regular_user.id, db)
    assert not await user_blocks.is_blocked_either_way(admin_user.id, regular_user.id, db)


