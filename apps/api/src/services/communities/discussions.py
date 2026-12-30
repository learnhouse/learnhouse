from typing import List, Union, Optional
from uuid import uuid4
from datetime import datetime, timezone
from enum import Enum
from sqlalchemy import func, true
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from fastapi import HTTPException, Request

from src.core.ee_hooks import audit_event
from src.core.ee_hooks import require_ee_resource_paid_access
from src.db.users import PublicUser, AnonymousUser, APITokenUser, User, UserReadAuthor
from src.security.auth import resolve_acting_user_id
from src.db.communities.communities import Community
from src.services.analytics.analytics import track
from src.services.analytics import events as analytics_events
from src.services.webhooks.dispatch import dispatch_webhooks
from src.db.communities.discussions import (
    Discussion,
    DiscussionReadWithCounts,
    DiscussionReadWithVoteStatus,
    DiscussionUpdate,
    DISCUSSION_LABELS,
)
from src.db.communities.discussion_comments import DiscussionComment
from src.db.communities.discussion_votes import DiscussionVote
from src.security.rbac import (
    check_resource_access,
    AccessAction,
    authorization_verify_if_user_is_anon,
    authorization_verify_based_on_org_admin_status,
)
from src.services.communities.moderation import (
    validate_discussion_content,
    enforce_posting_limits,
    utc_now_str,
)
from src.services.communities.access import (
    require_author_may_still_post,
    require_community_participant,
    require_token_in_community_org,
)
from src.security.api_token_utils import token_has_right
from src.services.moderation.user_blocks import not_blocked_by


class DiscussionSortBy(str, Enum):
    RECENT = "recent"      # ORDER BY creation_date DESC
    UPVOTES = "upvotes"    # ORDER BY upvote_count DESC
    HOT = "hot"            # ORDER BY hot_score DESC


# "hot" ranks in Python; bound how many recent threads it considers.
HOT_WINDOW = 500


def calculate_hot_score(upvotes: int, creation_date: str) -> float:
    """
    Calculate hot score using Hacker News algorithm.

    Formula: (votes - 1) / (hours + 2)^1.8

    This ensures:
    - New posts get initial visibility
    - Posts decay naturally over time
    - High-voted posts stay visible longer
    """
    GRAVITY = 1.8  # Higher = faster decay
    BASE_HOURS = 2  # Prevents division issues for new posts

    try:
        created = datetime.fromisoformat(creation_date.replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError):
        created = datetime.now(timezone.utc)

    now = datetime.now(timezone.utc)
    hours = max(0, (now - created).total_seconds() / 3600)

    return (upvotes - 1) / pow(hours + BASE_HOURS, GRAVITY)


def validate_label(label: str) -> str:
    """Validate that the label is a valid discussion label."""
    valid_labels = {label_def["id"] for label_def in DISCUSSION_LABELS}
    if label not in valid_labels:
        return "general"
    return label


async def _can_moderate(
    request: Request,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    acting_user_id: int,
    action: AccessAction,
    community: Community,
    db_session: AsyncSession,
) -> bool:
    """Whether the caller may moderate discussions of ``community``.

    API tokens moderate through their own rights, never their creator's role.
    """
    if isinstance(current_user, APITokenUser):
        decision = await check_resource_access(
            request, db_session, current_user, community.community_uuid, action,
            raise_on_deny=False,
        )
        return decision.allowed
    return await authorization_verify_based_on_org_admin_status(
        request, acting_user_id, action.value, community.community_uuid, db_session
    )


def _is_author(
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    acting_user_id: int,
    discussion: Discussion,
) -> bool:
    """A token edits its creator's posts only while it may post itself."""
    if discussion.author_id != acting_user_id:
        return False
    if isinstance(current_user, APITokenUser):
        return token_has_right(current_user, "discussions", "action_create")
    return True


async def _comment_counts(
    db_session: AsyncSession, discussion_ids: List[int], viewer_id: int = 0
) -> dict[int, int]:
    """Comment totals per discussion, in one grouped query.

    Counts exactly what ``get_comment_count`` counts: every comment row on the
    discussion, minus replies from people ``viewer_id`` blocked (the comment
    list hides those). Discussions without comments are absent from the map.
    """
    if not discussion_ids:
        return {}
    statement = (
        select(DiscussionComment.discussion_id, func.count(DiscussionComment.id))
        .where(DiscussionComment.discussion_id.in_(discussion_ids))  # type: ignore
    )
    if viewer_id:
        statement = statement.where(not_blocked_by(DiscussionComment.author_id, viewer_id))
    statement = statement.group_by(DiscussionComment.discussion_id)
    rows = (await db_session.execute(statement)).all()
    return {discussion_id: count for discussion_id, count in rows}


async def create_discussion(
    request: Request,
    community_uuid: str,
    title: str,
    content: str,
    label: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
    emoji: Optional[str] = None,
) -> DiscussionReadWithVoteStatus:
    """
    Create a new discussion in a community.

    Requires a member of the community's org allowed to post who can read
    the community. Author automatically upvotes their own discussion.
    """
    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(current_user.id)

    # Check if user can read the community
    await check_resource_access(
        request, db_session, current_user, community_uuid, AccessAction.READ
    )
    await require_ee_resource_paid_access(request, db_session, current_user, community_uuid)

    # Get the community
    community_statement = select(Community).where(
        Community.community_uuid == community_uuid
    )
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    author_id = await require_community_participant(current_user, community, db_session)

    # Apply per-user posting limits (slow mode, daily caps, account age, email)
    await enforce_posting_limits(author_id, community, db_session, current_user=current_user)

    # Check content moderation
    await validate_discussion_content(title, content, community.id, db_session)

    # Validate label
    validated_label = validate_label(label)

    # Create discussion
    now = utc_now_str()
    discussion = Discussion(
        title=title,
        content=content,
        label=validated_label,
        emoji=emoji,
        community_id=community.id,
        org_id=community.org_id,
        author_id=author_id,
        discussion_uuid=f"discussion_{uuid4()}",
        upvote_count=1,  # Author's auto-upvote
        is_pinned=False,
        is_locked=False,
        creation_date=now,
        update_date=now,
    )

    db_session.add(discussion)
    # Flush to assign discussion.id without ending the transaction, so the
    # author's auto-upvote vote row is written atomically with the discussion.
    # Previously the vote was committed in a *second* transaction after the
    # discussion was already persisted; if that second commit failed the
    # discussion was left with upvote_count=1 but no matching vote row, a
    # permanently inflated, unremovable phantom upvote.
    await db_session.flush()

    # Create auto-upvote from author in the same transaction
    vote = DiscussionVote(
        discussion_id=discussion.id,
        user_id=author_id,
        vote_uuid=f"vote_{uuid4()}",
        creation_date=str(datetime.now()),
    )
    db_session.add(vote)

    await db_session.commit()
    await db_session.refresh(discussion)

    # Track discussion posted event
    await track(
        event_name=analytics_events.DISCUSSION_POSTED,
        org_id=community.org_id,
        user_id=author_id,
        properties={
            "community_uuid": community_uuid,
            "discussion_uuid": discussion.discussion_uuid,
            "label": validated_label,
        },
    )
    # Get author info (the real user, also for API-token callers)
    author_statement = select(User).where(User.id == discussion.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()

    await dispatch_webhooks(
        event_name=analytics_events.DISCUSSION_POSTED,
        org_id=community.org_id,
        data={
            "user": {
                "user_uuid": author.user_uuid if author else "",
                "email": author.email if author else "",
                "username": author.username if author else "",
            },
            "discussion": {"discussion_uuid": discussion.discussion_uuid, "title": discussion.title},
            "community": {"community_uuid": community_uuid},
        },
    )

    from src.services.feature_notifications import notify_discussion_posted, notify_posting_burst

    await notify_discussion_posted(db_session, community=community, discussion=discussion, author_id=author_id)
    await notify_posting_burst(db_session, community=community, author_id=author_id, current_user=current_user)

    return DiscussionReadWithVoteStatus(
        **discussion.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=True,
    )


async def get_discussion(
    request: Request,
    discussion_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> DiscussionReadWithCounts:
    """
    Get a discussion by UUID.
    """
    # Get discussion
    statement = select(Discussion).where(Discussion.discussion_uuid == discussion_uuid)
    discussion = (await db_session.execute(statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    # Get community and check access
    community_statement = select(Community).where(Community.id == discussion.community_id)
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    await check_resource_access(request, db_session, current_user, community.community_uuid, AccessAction.READ)
    await require_ee_resource_paid_access(request, db_session, current_user, community.community_uuid)

    # Get author info
    author_statement = select(User).where(User.id == discussion.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()

    # Check if user has voted
    has_voted = False
    viewer_id = resolve_acting_user_id(current_user)
    if viewer_id != 0:
        vote_statement = select(DiscussionVote).where(
            DiscussionVote.discussion_id == discussion.id,
            DiscussionVote.user_id == viewer_id,
        )
        vote = (await db_session.execute(vote_statement)).scalars().first()
        has_voted = vote is not None

    comment_counts = await _comment_counts(db_session, [discussion.id], viewer_id)

    return DiscussionReadWithCounts(
        **discussion.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=has_voted,
        comment_count=comment_counts.get(discussion.id, 0),
    )


async def _hot_page(
    db_session: AsyncSession, newest_first, offset: int, limit: int
) -> List[Discussion]:
    """One page of ``newest_first``, reordered by hot score.

    The newest HOT_WINDOW threads are ranked against each other, whatever page
    is asked for; older ones follow by date, so paging still reaches them.
    """
    rows = (await db_session.execute(
        newest_first
        .with_only_columns(Discussion.id, Discussion.upvote_count, Discussion.creation_date)
        .limit(max(HOT_WINDOW, offset + limit))
    )).all()
    # The sort is stable: threads with the same score stay newest first.
    ranked = sorted(
        rows[:HOT_WINDOW],
        key=lambda row: calculate_hot_score(row.upvote_count, row.creation_date),
        reverse=True,
    ) + list(rows[HOT_WINDOW:])
    page_ids = [row.id for row in ranked[offset:offset + limit]]
    threads = (await db_session.execute(
        newest_first.where(Discussion.id.in_(page_ids))  # type: ignore
    )).scalars().all()
    return sorted(threads, key=lambda d: page_ids.index(d.id))


async def get_discussions_by_community(
    request: Request,
    community_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
    sort_by: DiscussionSortBy = DiscussionSortBy.RECENT,
    page: int = 1,
    limit: int = 10,
    label: Optional[str] = None,
) -> List[DiscussionReadWithCounts]:
    """
    Get paginated list of discussions for a community with sorting.
    Pinned discussions are always returned first.
    """
    # Check if user can read the community
    await check_resource_access(
        request, db_session, current_user, community_uuid, AccessAction.READ
    )
    await require_ee_resource_paid_access(request, db_session, current_user, community_uuid)

    # Get the community
    community_statement = select(Community).where(
        Community.community_uuid == community_uuid
    )
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    offset = (page - 1) * limit

    # Threads started by people the viewer blocked are left out of the list.
    viewer_id = resolve_acting_user_id(current_user)
    visible = not_blocked_by(Discussion.author_id, viewer_id) if viewer_id else true()

    # For first page, get pinned discussions first
    pinned_discussions = []
    if page == 1:
        pinned_query = select(Discussion).where(
            Discussion.community_id == community.id,
            Discussion.is_pinned == True,
            visible,
        )
        if label:
            pinned_query = pinned_query.where(Discussion.label == label)
        pinned_discussions = list((await db_session.execute(pinned_query)).scalars().all())

    # Get non-pinned discussions with sorting
    non_pinned_query = select(Discussion).where(
        Discussion.community_id == community.id,
        Discussion.is_pinned == False,
        visible,
    )
    if label:
        non_pinned_query = non_pinned_query.where(Discussion.label == label)

    # Apply sorting. Ending on the id gives equal threads one fixed order, so
    # pages neither repeat nor skip any. HOT starts from newest first too.
    if sort_by == DiscussionSortBy.UPVOTES:
        non_pinned_query = non_pinned_query.order_by(Discussion.upvote_count.desc())  # type: ignore
    non_pinned_query = non_pinned_query.order_by(
        Discussion.creation_date.desc(), Discussion.id.desc()  # type: ignore
    )

    # Calculate adjusted offset and limit for non-pinned discussions. Page one
    # spends some of its slots on pinned threads, so later pages start that
    # many non-pinned threads earlier; otherwise "load more" skips threads.
    if page == 1:
        pinned_count = len(pinned_discussions)
        adjusted_offset = 0
        adjusted_limit = limit - pinned_count
    else:
        pinned_total_query = select(func.count()).select_from(Discussion).where(
            Discussion.community_id == community.id,
            Discussion.is_pinned == True,
            visible,
        )
        if label:
            pinned_total_query = pinned_total_query.where(Discussion.label == label)
        pinned_total = (await db_session.execute(pinned_total_query)).scalar() or 0
        adjusted_offset = max(0, offset - min(pinned_total, limit))
        adjusted_limit = limit

    if adjusted_limit > 0 and sort_by == DiscussionSortBy.HOT:
        non_pinned_discussions = await _hot_page(db_session, non_pinned_query, adjusted_offset, adjusted_limit)
    elif adjusted_limit > 0:
        non_pinned_query = non_pinned_query.offset(adjusted_offset).limit(adjusted_limit)
        non_pinned_discussions = list((await db_session.execute(non_pinned_query)).scalars().all())
    else:
        non_pinned_discussions = []

    # Combine: pinned first (only on page 1), then non-pinned
    discussions = (pinned_discussions if page == 1 else []) + non_pinned_discussions

    # Get all discussion IDs for batch operations
    discussion_ids = [d.id for d in discussions]
    author_ids = [d.author_id for d in discussions]

    # Batch fetch authors
    if author_ids:
        authors_query = select(User).where(User.id.in_(author_ids))  # type: ignore
        authors = (await db_session.execute(authors_query)).scalars().all()
        authors_map = {a.id: a for a in authors}
    else:
        authors_map = {}

    # Batch fetch user votes
    user_votes = set()
    if viewer_id != 0 and discussion_ids:
        votes_query = select(DiscussionVote).where(
            DiscussionVote.discussion_id.in_(discussion_ids),  # type: ignore
            DiscussionVote.user_id == viewer_id,
        )
        votes = (await db_session.execute(votes_query)).scalars().all()
        user_votes = {v.discussion_id for v in votes}

    # Batch fetch comment counts for the page
    comment_counts = await _comment_counts(db_session, discussion_ids, viewer_id)

    # Build response
    result = []
    for discussion in discussions:
        author = authors_map.get(discussion.author_id)
        has_voted = discussion.id in user_votes

        result.append(
            DiscussionReadWithCounts(
                **discussion.model_dump(),
                author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
                has_voted=has_voted,
                comment_count=comment_counts.get(discussion.id, 0),
            )
        )

    return result


async def update_discussion(
    request: Request,
    discussion_uuid: str,
    discussion_object: DiscussionUpdate,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> DiscussionReadWithVoteStatus:
    """
    Update a discussion.

    Requires discussion author or admin role.
    Authors can edit their discussions up to 2 times; admins without a limit.
    """
    # Resolve API tokens to their creator so admin/author checks run against
    # a real user id rather than the token id (which is 0).
    acting_user_id = resolve_acting_user_id(current_user)

    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(acting_user_id)

    # Get discussion
    statement = select(Discussion).where(Discussion.discussion_uuid == discussion_uuid)
    discussion = (await db_session.execute(statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    # Get community
    community_statement = select(Community).where(Community.id == discussion.community_id)
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    require_token_in_community_org(current_user, community)

    # Check if user is author or admin
    is_author = _is_author(current_user, acting_user_id, discussion)
    is_admin = await _can_moderate(
        request, current_user, acting_user_id, AccessAction.UPDATE, community, db_session
    )

    if not is_author and not is_admin:
        raise HTTPException(status_code=403, detail="You don't have permission to update this discussion")
    if not is_admin:
        await require_author_may_still_post(
            request, current_user, community, discussion, db_session
        )
        await enforce_posting_limits(
            acting_user_id, community, db_session, current_user=current_user, kind="edit"
        )

    # Check edit limit for authors (admins can edit unlimited)
    max_edits = 2

    if is_author and not is_admin and discussion.edit_count >= max_edits:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "EDIT_LIMIT_REACHED",
                "message": f"You have reached the maximum number of edits ({max_edits}). You can no longer edit this discussion.",
                "edit_count": discussion.edit_count,
                "max_edits": max_edits,
            }
        )

    # Check content moderation for updated fields
    title_to_check = discussion_object.title if discussion_object.title is not None else discussion.title
    content_to_check = discussion_object.content if discussion_object.content is not None else discussion.content
    await validate_discussion_content(title_to_check, content_to_check or "", discussion.community_id, db_session)

    # Update fields
    if discussion_object.title is not None:
        discussion.title = discussion_object.title
    if discussion_object.content is not None:
        discussion.content = discussion_object.content
    if discussion_object.label is not None:
        discussion.label = validate_label(discussion_object.label)
    if discussion_object.emoji is not None:
        # Allow setting emoji to empty string to clear it
        discussion.emoji = discussion_object.emoji if discussion_object.emoji else None

    # Increment edit count for authors
    if is_author:
        discussion.edit_count += 1

    discussion.update_date = utc_now_str()

    db_session.add(discussion)
    await db_session.commit()
    await db_session.refresh(discussion)

    # Get author info
    author_statement = select(User).where(User.id == discussion.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()

    # Check if user has voted
    vote_statement = select(DiscussionVote).where(
        DiscussionVote.discussion_id == discussion.id,
        DiscussionVote.user_id == acting_user_id,
    )
    vote = (await db_session.execute(vote_statement)).scalars().first()

    return DiscussionReadWithVoteStatus(
        **discussion.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=vote is not None,
    )

async def pin_discussion(
    request: Request,
    discussion_uuid: str,
    is_pinned: bool,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> DiscussionReadWithVoteStatus:
    """
    Pin or unpin a discussion.

    Requires community admin or maintainer role. Authors cannot pin.
    """
    acting_user_id = resolve_acting_user_id(current_user)
    await authorization_verify_if_user_is_anon(acting_user_id)

    statement = select(Discussion).where(Discussion.discussion_uuid == discussion_uuid)
    discussion = (await db_session.execute(statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    community_statement = select(Community).where(Community.id == discussion.community_id)
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    require_token_in_community_org(current_user, community)

    is_admin = await _can_moderate(
        request, current_user, acting_user_id, AccessAction.UPDATE, community, db_session
    )

    if not is_admin:
        raise HTTPException(status_code=403, detail="Only community moderators can pin discussions")

    discussion.is_pinned = is_pinned
    discussion.update_date = utc_now_str()
    db_session.add(discussion)
    await db_session.commit()
    await db_session.refresh(discussion)
    audit_event(
        request, action="discussion.pinned" if is_pinned else "discussion.unpinned",
        org_id=community.org_id, actor=current_user,
        target_type="discussion", target_id=discussion.discussion_uuid, target_name=discussion.title,
        details={"community_uuid": community.community_uuid, "community_name": community.name},
    )

    await dispatch_webhooks(
        event_name="discussion_pinned",
        org_id=community.org_id,
        data={
            "discussion_uuid": discussion.discussion_uuid,
            "title": discussion.title,
            "is_pinned": is_pinned,
            "community_uuid": community.community_uuid,
        },
    )

    # Get author info
    author_statement = select(User).where(User.id == discussion.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()

    # Check if user has voted
    vote_statement = select(DiscussionVote).where(
        DiscussionVote.discussion_id == discussion.id,
        DiscussionVote.user_id == acting_user_id,
    )
    vote = (await db_session.execute(vote_statement)).scalars().first()

    return DiscussionReadWithVoteStatus(
        **discussion.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=vote is not None,
    )

async def lock_discussion(
    request: Request,
    discussion_uuid: str,
    is_locked: bool,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> DiscussionReadWithVoteStatus:
    """
    Lock or unlock a discussion.

    Requires community admin or maintainer role. Authors cannot lock.
    """
    acting_user_id = resolve_acting_user_id(current_user)
    await authorization_verify_if_user_is_anon(acting_user_id)

    statement = select(Discussion).where(Discussion.discussion_uuid == discussion_uuid)
    discussion = (await db_session.execute(statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    community_statement = select(Community).where(Community.id == discussion.community_id)
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    require_token_in_community_org(current_user, community)

    is_admin = await _can_moderate(
        request, current_user, acting_user_id, AccessAction.UPDATE, community, db_session
    )

    if not is_admin:
        raise HTTPException(status_code=403, detail="Only community moderators can lock discussions")

    discussion.is_locked = is_locked
    discussion.update_date = utc_now_str()
    db_session.add(discussion)
    await db_session.commit()
    await db_session.refresh(discussion)
    audit_event(
        request, action="discussion.locked" if is_locked else "discussion.unlocked",
        org_id=community.org_id, actor=current_user,
        target_type="discussion", target_id=discussion.discussion_uuid, target_name=discussion.title,
        details={"community_uuid": community.community_uuid, "community_name": community.name},
    )

    await dispatch_webhooks(
        event_name="discussion_locked",
        org_id=community.org_id,
        data={
            "discussion_uuid": discussion.discussion_uuid,
            "title": discussion.title,
            "is_locked": is_locked,
            "community_uuid": community.community_uuid,
        },
    )

    # Get author info
    author_statement = select(User).where(User.id == discussion.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()

    # Check if user has voted
    vote_statement = select(DiscussionVote).where(
        DiscussionVote.discussion_id == discussion.id,
        DiscussionVote.user_id == acting_user_id,
    )
    vote = (await db_session.execute(vote_statement)).scalars().first()

    return DiscussionReadWithVoteStatus(
        **discussion.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=vote is not None,
    )

async def delete_discussion(
    request: Request,
    discussion_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> dict:
    """
    Delete a discussion.

    Requires discussion author or admin role.
    """
    acting_user_id = resolve_acting_user_id(current_user)

    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(acting_user_id)

    # Get discussion
    statement = select(Discussion).where(Discussion.discussion_uuid == discussion_uuid)
    discussion = (await db_session.execute(statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    # Get community
    community_statement = select(Community).where(Community.id == discussion.community_id)
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    require_token_in_community_org(current_user, community)

    # Check if user is author or admin
    is_author = _is_author(current_user, acting_user_id, discussion)
    is_admin = await _can_moderate(
        request, current_user, acting_user_id, AccessAction.DELETE, community, db_session
    )

    if not is_author and not is_admin:
        raise HTTPException(status_code=403, detail="You don't have permission to delete this discussion")

    deleted_discussion = (discussion.discussion_uuid, discussion.title)
    await db_session.delete(discussion)
    await db_session.commit()
    audit_event(
        request, action="discussion.deleted", org_id=community.org_id, actor=current_user,
        target_type="discussion", target_id=deleted_discussion[0], target_name=deleted_discussion[1],
        details={"community_uuid": community.community_uuid, "community_name": community.name,
                 "moderated": not is_author},
    )

    return {"detail": "Discussion deleted"}


async def set_discussion_answer(
    request: Request,
    discussion_uuid: str,
    comment_uuid: Optional[str],
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> DiscussionReadWithVoteStatus:
    """
    Mark one reply as the answer to a discussion, or clear it (comment_uuid None).

    Allowed for the discussion author (while they may still post in the
    thread) and for community moderators. The reply must belong to this
    discussion.
    """
    acting_user_id = resolve_acting_user_id(current_user)
    await authorization_verify_if_user_is_anon(acting_user_id)

    statement = select(Discussion).where(Discussion.discussion_uuid == discussion_uuid)
    discussion = (await db_session.execute(statement)).scalars().first()
    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    community_statement = select(Community).where(Community.id == discussion.community_id)
    community = (await db_session.execute(community_statement)).scalars().first()
    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    require_token_in_community_org(current_user, community)

    is_author = _is_author(current_user, acting_user_id, discussion)
    is_admin = await _can_moderate(
        request, current_user, acting_user_id, AccessAction.UPDATE, community, db_session
    )
    if not is_author and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="Only the discussion author or a moderator can choose the answer",
        )
    if not is_admin:
        await require_author_may_still_post(
            request, current_user, community, discussion, db_session
        )

    answer_id: Optional[int] = None
    if comment_uuid:
        comment_statement = select(DiscussionComment).where(
            DiscussionComment.comment_uuid == comment_uuid
        )
        comment = (await db_session.execute(comment_statement)).scalars().first()
        # A reply from another thread is treated as missing, so uuids of
        # other discussions cannot be probed through this endpoint.
        if not comment or comment.discussion_id != discussion.id:
            raise HTTPException(status_code=404, detail="Comment not found in this discussion")
        answer_id = comment.id

    # Not an edit of the post itself: update_date and edit_count stay put.
    discussion.answer_comment_id = answer_id
    db_session.add(discussion)
    await db_session.commit()
    await db_session.refresh(discussion)

    author_statement = select(User).where(User.id == discussion.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()
    vote_statement = select(DiscussionVote).where(
        DiscussionVote.discussion_id == discussion.id,
        DiscussionVote.user_id == acting_user_id,
    )
    vote = (await db_session.execute(vote_statement)).scalars().first()

    return DiscussionReadWithVoteStatus(
        **discussion.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=vote is not None,
    )
