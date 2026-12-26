from typing import List, Union
from uuid import uuid4
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession
from fastapi import HTTPException, Request

from src.core.ee_hooks import require_ee_resource_paid_access
from src.db.users import PublicUser, AnonymousUser, APITokenUser, User, UserReadAuthor
from src.db.communities.communities import Community
from src.db.communities.discussions import Discussion
from src.db.communities.discussion_comments import (
    DiscussionComment,
    DiscussionCommentReadWithVoteStatus,
    DiscussionCommentUpdate,
)
from src.services.communities.comment_votes import get_user_votes_for_comments
from src.security.rbac import check_resource_access, AccessAction, authorization_verify_if_user_is_anon
from src.services.communities.moderation import (
    enforce_auto_lock,
    enforce_posting_limits,
    utc_now_str,
    validate_comment_content,
)
from src.services.webhooks.dispatch import dispatch_webhooks
from src.services.analytics import events as analytics_events
from src.services.analytics.analytics import track
from src.services.communities.access import (
    require_author_may_still_post,
    require_community_participant,
)
from src.services.communities.discussions import _can_moderate
from src.security.api_token_utils import token_has_right
from src.security.auth import resolve_acting_user_id
from src.services.moderation.user_blocks import not_blocked_by


async def _is_comment_author(
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    comment: DiscussionComment,
    db_session: AsyncSession,
) -> bool:
    """API tokens act as their creator, but only inside their own org and
    while they may still post."""
    if not isinstance(current_user, APITokenUser):
        return comment.author_id == current_user.id
    if comment.author_id != current_user.created_by_user_id:
        return False
    if not token_has_right(current_user, "discussions", "action_create"):
        return False
    discussion_org_id = (await db_session.execute(
        select(Discussion.org_id).where(Discussion.id == comment.discussion_id)
    )).scalars().first()
    return discussion_org_id == current_user.org_id


async def create_comment(
    request: Request,
    discussion_uuid: str,
    content: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> DiscussionCommentReadWithVoteStatus:
    """
    Create a new comment on a discussion.

    Requires authenticated user who can read the community.
    """
    # Verify user is not anonymous
    await authorization_verify_if_user_is_anon(current_user.id)

    # Get the discussion
    discussion_statement = select(Discussion).where(
        Discussion.discussion_uuid == discussion_uuid
    )
    discussion = (await db_session.execute(discussion_statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    # Get the community and check read access
    community_statement = select(Community).where(
        Community.id == discussion.community_id
    )
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    await check_resource_access(
        request, db_session, current_user, community.community_uuid, AccessAction.READ
    )
    await require_ee_resource_paid_access(request, db_session, current_user, community.community_uuid)

    author_id = await require_community_participant(current_user, community, db_session)

    # Lazily lock stale threads when auto_lock_days is set
    await enforce_auto_lock(discussion, community, db_session)

    # Check if discussion is locked (including freshly auto-locked)
    if discussion.is_locked:
        raise HTTPException(
            status_code=403,
            detail="This discussion is locked and cannot receive new comments"
        )

    await enforce_posting_limits(
        author_id, community, db_session, current_user=current_user, kind="reply"
    )
    await validate_comment_content(content, community.id, db_session)

    # Create comment
    now = utc_now_str()
    comment = DiscussionComment(
        content=content,
        discussion_id=discussion.id,
        author_id=author_id,
        comment_uuid=f"comment_{uuid4()}",
        creation_date=now,
        update_date=now,
    )

    db_session.add(comment)
    await db_session.commit()
    await db_session.refresh(comment)

    await track(
        event_name=analytics_events.COMMENT_POSTED,
        org_id=community.org_id,
        user_id=author_id,
        properties={
            "community_uuid": community.community_uuid,
            "discussion_uuid": discussion.discussion_uuid,
        },
    )

    # Get author info
    author_statement = select(User).where(User.id == comment.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()

    await dispatch_webhooks(
        event_name="comment_created",
        org_id=community.org_id,
        data={
            "user": {
                "user_uuid": author.user_uuid if author else "",
                "email": author.email if author else "",
                "username": author.username if author else "",
            },
            "comment": {"comment_uuid": comment.comment_uuid},
            "discussion": {"discussion_uuid": discussion.discussion_uuid, "title": discussion.title},
            "community": {"community_uuid": community.community_uuid},
        },
    )

    from src.services.feature_notifications import notify_discussion_comment, notify_posting_burst

    await notify_discussion_comment(
        db_session, community=community, discussion=discussion, comment=comment, author_id=author_id
    )
    await notify_posting_burst(
        db_session, community=community, author_id=author_id, current_user=current_user, replied_to=discussion
    )

    return DiscussionCommentReadWithVoteStatus(
        **comment.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=False,  # User just created it, hasn't voted yet
    )


async def get_comments_by_discussion(
    request: Request,
    discussion_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
    page: int = 1,
    limit: int = 50,
) -> List[DiscussionCommentReadWithVoteStatus]:
    """
    Get paginated list of comments for a discussion.
    """
    # Get the discussion
    discussion_statement = select(Discussion).where(
        Discussion.discussion_uuid == discussion_uuid
    )
    discussion = (await db_session.execute(discussion_statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    # Get the community and check read access
    community_statement = select(Community).where(
        Community.id == discussion.community_id
    )
    community = (await db_session.execute(community_statement)).scalars().first()

    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    await check_resource_access(
        request, db_session, current_user, community.community_uuid, AccessAction.READ
    )
    await require_ee_resource_paid_access(request, db_session, current_user, community.community_uuid)

    offset = (page - 1) * limit

    # Get comments (replies from people the viewer blocked are left out)
    query = select(DiscussionComment).where(DiscussionComment.discussion_id == discussion.id)
    viewer_id = resolve_acting_user_id(current_user)
    if viewer_id:
        query = query.where(not_blocked_by(DiscussionComment.author_id, viewer_id))
    query = (
        query
        .order_by(DiscussionComment.creation_date.asc(), DiscussionComment.id.asc())  # type: ignore
        .offset(offset)
        .limit(limit)
    )

    comments = (await db_session.execute(query)).scalars().all()

    # Batch fetch authors
    author_ids = [c.author_id for c in comments]
    authors_query = select(User).where(User.id.in_(author_ids))  # type: ignore
    authors = (await db_session.execute(authors_query)).scalars().all()
    authors_map = {a.id: a for a in authors}

    # Get user's votes for these comments
    comment_ids = [c.id for c in comments]
    user_votes = await get_user_votes_for_comments(comment_ids, viewer_id, db_session)

    # Build response
    result = []
    for comment in comments:
        author = authors_map.get(comment.author_id)
        result.append(
            DiscussionCommentReadWithVoteStatus(
                **comment.model_dump(),
                author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
                has_voted=user_votes.get(comment.id, False),
            )
        )

    return result


async def update_comment(
    request: Request,
    comment_uuid: str,
    comment_update: DiscussionCommentUpdate,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> DiscussionCommentReadWithVoteStatus:
    """
    Update a comment.

    Requires comment author or admin role.
    """
    await authorization_verify_if_user_is_anon(current_user.id)

    # Get the comment
    comment_statement = select(DiscussionComment).where(
        DiscussionComment.comment_uuid == comment_uuid
    )
    comment = (await db_session.execute(comment_statement)).scalars().first()

    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    # Check if user is the author
    if not await _is_comment_author(current_user, comment, db_session):
        raise HTTPException(
            status_code=403,
            detail="You can only edit your own comments"
        )

    # Get the discussion to find community for moderation
    discussion_statement = select(Discussion).where(
        Discussion.id == comment.discussion_id
    )
    discussion = (await db_session.execute(discussion_statement)).scalars().first()
    community = None
    if discussion:
        community = (await db_session.execute(
            select(Community).where(Community.id == discussion.community_id)
        )).scalars().first()
    if not community:
        raise HTTPException(status_code=404, detail="Discussion not found")

    # Moderators keep editing their own comments; other authors only while
    # they can still post there and the thread is open.
    if not await _can_moderate(
        request, current_user, resolve_acting_user_id(current_user),
        AccessAction.UPDATE, community, db_session,
    ):
        await require_author_may_still_post(
            request, current_user, community, discussion, db_session
        )
        await enforce_posting_limits(
            comment.author_id, community, db_session, current_user=current_user, kind="edit"
        )

    # Check content moderation for updated content
    if comment_update.content is not None:
        await validate_comment_content(
            comment_update.content, discussion.community_id, db_session
        )

    # Update fields
    if comment_update.content is not None:
        comment.content = comment_update.content

    comment.update_date = utc_now_str()

    db_session.add(comment)
    await db_session.commit()
    await db_session.refresh(comment)

    # Get author info
    author_statement = select(User).where(User.id == comment.author_id)
    author = (await db_session.execute(author_statement)).scalars().first()

    # Get user's vote status
    user_votes = await get_user_votes_for_comments(
        [comment.id], resolve_acting_user_id(current_user), db_session
    )

    return DiscussionCommentReadWithVoteStatus(
        **comment.model_dump(),
        author=UserReadAuthor.model_validate(author.model_dump()) if author else None,
        has_voted=user_votes.get(comment.id, False),
    )


async def delete_comment(
    request: Request,
    comment_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> dict:
    """
    Delete a comment.

    Requires comment author or admin role.
    """
    await authorization_verify_if_user_is_anon(current_user.id)

    # Get the comment
    comment_statement = select(DiscussionComment).where(
        DiscussionComment.comment_uuid == comment_uuid
    )
    comment = (await db_session.execute(comment_statement)).scalars().first()

    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")

    # Get discussion to check community admin status
    discussion_statement = select(Discussion).where(
        Discussion.id == comment.discussion_id
    )
    discussion = (await db_session.execute(discussion_statement)).scalars().first()

    # Check if user is the author or has admin rights
    is_author = await _is_comment_author(current_user, comment, db_session)

    if not is_author:
        # Check if user is admin of the community
        if discussion:
            community_statement = select(Community).where(
                Community.id == discussion.community_id
            )
            community = (await db_session.execute(community_statement)).scalars().first()

            if community:
                try:
                    await check_resource_access(
                        request, db_session, current_user, community.community_uuid, AccessAction.DELETE
                    )
                except HTTPException:
                    raise HTTPException(
                        status_code=403,
                        detail="You can only delete your own comments"
                    )
            else:
                raise HTTPException(
                    status_code=403,
                    detail="You can only delete your own comments"
                )
        else:
            raise HTTPException(
                status_code=403,
                detail="You can only delete your own comments"
            )

    # Deleting the accepted answer leaves the thread unanswered.
    if discussion and discussion.answer_comment_id == comment.id:
        discussion.answer_comment_id = None
        db_session.add(discussion)

    deleted_comment = comment.comment_uuid
    await db_session.delete(comment)
    await db_session.commit()
    if discussion is not None:
        from src.core.ee_hooks import audit_event

        audit_event(
            request, action="comment.deleted", org_id=discussion.org_id, actor=current_user,
            target_type="comment", target_id=deleted_comment,
            details={"discussion_uuid": discussion.discussion_uuid, "discussion_title": discussion.title,
                     "moderated": not is_author},
        )

    return {"detail": "Comment deleted"}


async def get_comment_count(
    request: Request,
    discussion_uuid: str,
    current_user: Union[PublicUser, AnonymousUser, APITokenUser],
    db_session: AsyncSession,
) -> int:
    """
    Get the count of comments for a discussion.

    The caller must be able to READ the parent community; otherwise the count
    would leak activity from private communities to anyone who can guess a
    discussion uuid. This mirrors the authorization of ``get_discussion``.
    """
    discussion_statement = select(Discussion).where(
        Discussion.discussion_uuid == discussion_uuid
    )
    discussion = (await db_session.execute(discussion_statement)).scalars().first()

    if not discussion:
        raise HTTPException(status_code=404, detail="Discussion not found")

    community = (await db_session.execute(
        select(Community).where(Community.id == discussion.community_id)
    )).scalars().first()
    if not community:
        raise HTTPException(status_code=404, detail="Community not found")

    await check_resource_access(
        request, db_session, current_user, community.community_uuid, AccessAction.READ
    )
    await require_ee_resource_paid_access(request, db_session, current_user, community.community_uuid)

    from sqlalchemy import func
    count_statement = select(func.count(DiscussionComment.id)).where(
        DiscussionComment.discussion_id == discussion.id
    )
    # Match the comment list: replies from people the viewer blocked are hidden.
    viewer_id = resolve_acting_user_id(current_user)
    if viewer_id:
        count_statement = count_statement.where(not_blocked_by(DiscussionComment.author_id, viewer_id))
    count = (await db_session.execute(count_statement)).scalar_one_or_none()

    return count or 0
