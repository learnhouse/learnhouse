"""Posting limits across the discussion and reply write paths."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlmodel import select
from sqlalchemy.dialects import postgresql

from src.db.communities.communities import Community, CommunityCreate, CommunityUpdate
from src.db.communities.discussion_comments import DiscussionComment, DiscussionCommentUpdate
from src.db.communities.discussions import Discussion, DiscussionUpdate
from src.db.notifications import Notification
from src.db.org_invitations import OrgInvitation
from src.db.resource_authors import ResourceAuthor
from src.db.trail_runs import TrailRun
from src.db.trails import Trail
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.usergroups import UserGroup
from src.db.users import APITokenUser
from src.services.communities.comments import create_comment, update_comment
from src.services.communities.communities import create_community, update_community
from src.services.communities.discussions import create_discussion, update_discussion
from src.services.communities.moderation import enforce_posting_limits, get_community_settings

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def community(db, org, user_role, monkeypatch):
    user_role.rights = {
        **user_role.rights,
        "discussions": {**user_role.rights["discussions"], "action_create": True},
    }
    for module in ("comments", "discussions"):
        monkeypatch.setattr(f"src.services.communities.{module}.dispatch_webhooks", AsyncMock())
    for target in ("posted", "comment"):
        monkeypatch.setattr(f"src.services.feature_notifications.notify_discussion_{target}", AsyncMock())
    row = Community(name="Forum", community_uuid="community_test", org_id=org.id)
    db.add(row)
    await db.commit()
    return row


async def test_defaults_only_on_public_creation(db, org, community, admin_user, mock_request):
    public = await create_community(mock_request, org.id, CommunityCreate(name="Open"), admin_user, db)
    private = await create_community(
        mock_request, org.id, CommunityCreate(name="Private", public=False), admin_user, db
    )
    assert public.moderation_settings == {
        "min_account_age_days": 1, "max_posts_per_day": 2, "max_replies_per_day": 40,
    }
    persisted = await db.get(Community, public.id, populate_existing=True)
    assert persisted.moderation_settings == public.moderation_settings
    for row in (community, private):
        assert row.moderation_settings is None
        settings = get_community_settings(row)
        assert not any(settings[k] for k in public.moderation_settings)

    updated = await update_community(
        mock_request, private.community_uuid, CommunityUpdate(public=True), admin_user, db
    )
    assert updated.moderation_settings is None


async def test_separate_limits_across_threads_and_edits(db, community, regular_user, admin_user, mock_request):
    community.moderation_settings = {"max_posts_per_day": 1, "max_replies_per_day": 2}
    other = Discussion(
        title="Other", discussion_uuid="discussion_other", author_id=admin_user.id,
        community_id=community.id, org_id=community.org_id, creation_date="2020-01-01",
    )
    db.add(other)
    await db.commit()
    args = (mock_request, community.community_uuid, "Question", "Details", "general", regular_user, db)
    thread = await create_discussion(*args)
    reply = await create_comment(mock_request, thread.discussion_uuid, "Reply", regular_user, db)
    await create_comment(mock_request, other.discussion_uuid, "Second", regular_user, db)
    # Corrections are possible even when both quotas are full.
    await update_discussion(
        mock_request, thread.discussion_uuid, DiscussionUpdate(title="Edited"), regular_user, db
    )
    await update_comment(
        mock_request, reply.comment_uuid, DiscussionCommentUpdate(content="Edited"), regular_user, db
    )
    with pytest.raises(HTTPException) as exc:
        await create_comment(mock_request, other.discussion_uuid, "Another", regular_user, db)
    assert exc.value.detail["code"] == "MODERATION_DAILY_LIMIT"
    with pytest.raises(HTTPException) as exc:
        await create_discussion(*args)
    assert exc.value.status_code == 429


async def test_slow_mode_spaces_out_discussions_not_replies(db, community, admin_user, regular_user, mock_request):
    community.moderation_settings = {"slow_mode_seconds": 60}
    args = (mock_request, community.community_uuid, "Question", "Details", "general")
    thread = await create_discussion(*args, admin_user, db)
    for text in ("Reply", "Another reply"):
        await create_comment(mock_request, thread.discussion_uuid, text, regular_user, db)
    await create_discussion(*args, regular_user, db)
    with pytest.raises(HTTPException) as exc:
        await create_discussion(*args, regular_user, db)
    assert exc.value.detail["code"] == "MODERATION_SLOW_MODE"


async def test_slow_mode_longer_than_the_calendar_still_counts_old_threads(db, community, regular_user):
    community.moderation_settings = {"slow_mode_seconds": 10**12}
    await enforce_posting_limits(regular_user.id, community, db)
    db.add(Discussion(
        title="Old", discussion_uuid="discussion_old", creation_date="2001-01-01 00:00:00",
        community_id=community.id, org_id=community.org_id, author_id=regular_user.id,
    ))
    await db.commit()
    with pytest.raises(HTTPException) as exc:
        await enforce_posting_limits(regular_user.id, community, db)
    assert exc.value.detail["code"] == "MODERATION_SLOW_MODE"

async def test_new_posts_keep_the_stored_date_format(db, community, regular_user, mock_request):
    thread = await create_discussion(
        mock_request, community.community_uuid, "Question", "Details", "general", regular_user, db
    )
    reply = await create_comment(mock_request, thread.discussion_uuid, "Reply", regular_user, db)
    for stored in (thread.creation_date, thread.update_date, reply.creation_date, reply.update_date):
        # The web and mobile apps read a date without an offset as UTC.
        value = datetime.fromisoformat(stored)
        assert value.tzinfo is None
        assert abs(datetime.now(timezone.utc) - value.replace(tzinfo=timezone.utc)) < timedelta(minutes=1)


async def test_account_rules_on_replies_and_edits(db, community, regular_user, mock_request):
    thread = await create_discussion(
        mock_request, community.community_uuid, "Question", "Details", "general", regular_user, db
    )
    reply = await create_comment(mock_request, thread.discussion_uuid, "Reply", regular_user, db)
    community.moderation_settings = {"min_account_age_days": 1}
    with pytest.raises(HTTPException) as exc:
        await create_comment(mock_request, thread.discussion_uuid, "Another", regular_user, db)
    assert exc.value.detail["code"] == "MODERATION_ACCOUNT_TOO_NEW"
    with pytest.raises(HTTPException) as exc:
        await update_discussion(
            mock_request, thread.discussion_uuid, DiscussionUpdate(title="Edited"), regular_user, db
        )
    assert exc.value.detail["code"] == "MODERATION_ACCOUNT_TOO_NEW"
    community.moderation_settings = {"require_email_verified": True}
    with pytest.raises(HTTPException) as exc:
        await update_comment(
            mock_request, reply.comment_uuid, DiscussionCommentUpdate(content="Edited"), regular_user, db
        )
    assert exc.value.detail["code"] == "MODERATION_EMAIL_UNVERIFIED"


async def test_limits_follow_author_not_token(db, community, admin_user, mock_request):
    community.moderation_settings = {"max_posts_per_day": 1}
    token = APITokenUser(
        id=90, org_id=community.org_id, created_by_user_id=admin_user.id,
        rights={"communities": {"action_read": True}, "discussions": {"action_create": True}},
    )
    args = (mock_request, community.community_uuid, "Question", "Details", "general")
    await create_discussion(*args, admin_user, db)
    await create_discussion(*args, admin_user, db)
    with pytest.raises(HTTPException) as exc:
        await create_discussion(*args, token, db)
    assert exc.value.status_code == 429
    token.rights["communities"]["action_update"] = True
    await create_discussion(*args, token, db)


@pytest.mark.parametrize("permission", ["action_update", "action_delete"])
async def test_only_linked_course_staff_and_moderators_bypass_limits(
    db, community, course, regular_user, user_role, permission
):
    community.moderation_settings = {"require_email_verified": True}
    db.add(ResourceAuthor(
        resource_uuid=course.course_uuid, user_id=regular_user.id,
        authorship="CONTRIBUTOR", authorship_status="ACTIVE",
    ))
    await db.commit()
    with pytest.raises(HTTPException) as exc:
        await enforce_posting_limits(regular_user.id, community, db)
    assert exc.value.detail["code"] == "MODERATION_EMAIL_UNVERIFIED"
    community.course_id = course.id
    await enforce_posting_limits(regular_user.id, community, db)
    community.course_id = None
    user_role.rights = {**user_role.rights, "communities": {permission: True}}
    await db.commit()
    await enforce_posting_limits(regular_user.id, community, db)


async def test_accepted_invitation_waives_only_age(db, community, regular_user, other_org):
    now = datetime.now(timezone.utc)
    invitation = OrgInvitation(
        invitation_uuid="invite", org_id=other_org.id, email=regular_user.email,
        status="accepted", accepted_user_id=regular_user.id, expires_at=now, created_at=now, updated_at=now,
    )
    db.add(invitation)
    community.moderation_settings = {"min_account_age_days": 1}
    await db.commit()
    with pytest.raises(HTTPException):
        await enforce_posting_limits(regular_user.id, community, db)
    invitation.org_id = community.org_id
    invitation.status = "pending"
    with pytest.raises(HTTPException):
        await enforce_posting_limits(regular_user.id, community, db)
    invitation.status = "accepted"
    await enforce_posting_limits(regular_user.id, community, db)
    db.add(Discussion(
        title="Q", community_id=community.id, org_id=community.org_id,
        author_id=regular_user.id, creation_date=str(now),
    ))
    community.moderation_settings = {"min_account_age_days": 1, "max_posts_per_day": 1}
    with pytest.raises(HTTPException) as exc:
        await enforce_posting_limits(regular_user.id, community, db)
    assert exc.value.status_code == 429
    community.moderation_settings = {"min_account_age_days": 1, "require_email_verified": True}
    with pytest.raises(HTTPException) as exc:
        await enforce_posting_limits(regular_user.id, community, db)
    assert exc.value.detail["code"] == "MODERATION_EMAIL_UNVERIFIED"


async def test_enrollment_needs_current_group_access(db, community, course, regular_user):
    now = datetime.now(timezone.utc)
    community.moderation_settings = {"min_account_age_days": 1}
    community.course_id = course.id
    trail = Trail(org_id=course.org_id, user_id=regular_user.id)
    group = UserGroup(name="Group", description="", org_id=course.org_id)
    db.add_all([trail, group])
    await db.flush()
    db.add(TrailRun(
        trail_id=trail.id, org_id=course.org_id, course_id=course.id, user_id=regular_user.id,
        creation_date=str(now), update_date=str(now),
    ))
    await db.commit()
    with pytest.raises(HTTPException):
        await enforce_posting_limits(regular_user.id, community, db)
    course.public = False
    with pytest.raises(HTTPException):
        await enforce_posting_limits(regular_user.id, community, db)
    grant = UserGroupResource(
        usergroup_id=group.id, org_id=course.org_id, resource_uuid=course.course_uuid,
        starts_at=now + timedelta(days=1),
    )
    db.add_all([grant, UserGroupUser(usergroup_id=group.id, org_id=course.org_id, user_id=regular_user.id)])
    await db.commit()
    with pytest.raises(HTTPException):
        await enforce_posting_limits(regular_user.id, community, db)
    grant.starts_at = None
    await enforce_posting_limits(regular_user.id, community, db)


async def _alerts(db):
    return (await db.execute(select(Notification).where(Notification.type == "community_burst"))).scalars().all()


async def test_admins_hear_once_a_day_about_an_account_that_posts_a_lot(
    db, community, admin_user, regular_user, mock_request
):
    # No limits at all here, like every community created before they had defaults.
    args = (mock_request, community.community_uuid, "Call us", "Call this number", "general")
    now = datetime.now(timezone.utc)
    db.add(Discussion(  # too old to count
        title="Hello", discussion_uuid="discussion_old", creation_date=str(now - timedelta(hours=73)),
        community_id=community.id, org_id=community.org_id, author_id=regular_user.id,
    ))
    # Two a day, like the limit for new communities, and somebody else saying hello.
    db.add_all(Discussion(
        title="Call us", discussion_uuid=f"discussion_{n}", creation_date=str(now - timedelta(hours=hours)),
        community_id=community.id, org_id=community.org_id, author_id=author,
    ) for n, (hours, author) in enumerate([(60, regular_user.id), (50, regular_user.id), (30, regular_user.id), (3, 999)]))
    await db.commit()
    await create_discussion(*args, regular_user, db)
    assert await _alerts(db) == []

    thread = await create_discussion(*args, regular_user, db)
    (alert,) = await _alerts(db)
    assert (alert.user_id, alert.audience, alert.priority) == (admin_user.id, "admin", "important")
    assert alert.data["path"] == "/dash/communities/test/discussions"
    assert alert.data["posts"] == 5
    assert "5 new discussions in 3 days" in alert.body and "Forum" in alert.title

    # Neither the next post nor its replies ring again today.
    await create_discussion(*args, regular_user, db)
    db.add_all(DiscussionComment(
        content="Call", comment_uuid=f"comment_{n}", creation_date=str(now),
        discussion_id=thread.id, author_id=regular_user.id,
    ) for n in range(40))
    await db.commit()
    await create_comment(mock_request, thread.discussion_uuid, "Call", regular_user, db)
    assert len(await _alerts(db)) == 1


async def test_many_replies_ring_too_and_moderators_never_do(db, community, admin_user, regular_user, mock_request):
    args = (mock_request, community.community_uuid, "Welcome", "Hi", "general")
    for _ in range(6):
        thread = await create_discussion(*args, admin_user, db)
    now = str(datetime.now(timezone.utc))
    db.add_all(DiscussionComment(
        content="Call", comment_uuid=f"comment_{n}", creation_date=now,
        discussion_id=thread.id, author_id=regular_user.id,
    ) for n in range(38))
    await db.commit()
    await create_comment(mock_request, thread.discussion_uuid, "Call", regular_user, db)
    assert await _alerts(db) == []
    await create_comment(mock_request, thread.discussion_uuid, "Call", regular_user, db)
    (alert,) = await _alerts(db)
    assert "40 replies in 24 hours" in alert.body
    assert alert.data["path"] == f"/community/test/discussion/{thread.discussion_uuid.removeprefix('discussion_')}"


async def test_rolling_window_is_per_community_and_locks_before_count(db, community, regular_user):
    other = Community(name="Other", community_uuid="community_other", org_id=community.org_id)
    other.moderation_settings = community.moderation_settings = {"max_posts_per_day": 1}
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(hours=23)).astimezone(timezone(timedelta(hours=-10)))
    thread = Discussion(
        title="Question", discussion_uuid="discussion_test", creation_date=str(recent),
        community_id=community.id, org_id=community.org_id, author_id=regular_user.id,
    )
    db.add_all([other, thread])
    await db.commit()
    await enforce_posting_limits(regular_user.id, other, db)
    with patch.object(db, "execute", wraps=db.execute) as execute:
        with pytest.raises(HTTPException) as exc:
            await enforce_posting_limits(regular_user.id, community, db)
    assert exc.value.status_code == 429
    # SQLite ignores locking clauses. Check the statements PostgreSQL sees.
    queries = [str(c.args[0].compile(dialect=postgresql.dialect())) for c in execute.await_args_list]
    count = next(i for i, sql in enumerate(queries) if "FROM discussion" in sql)
    assert any("FOR NO KEY UPDATE" in sql for sql in queries[:count])
    thread.creation_date = str((now - timedelta(hours=25)).astimezone(timezone(timedelta(hours=10))))
    await enforce_posting_limits(regular_user.id, community, db)
