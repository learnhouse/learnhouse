import re
import json
from datetime import datetime, timedelta, timezone
from math import ceil
from typing import List, Literal, Optional, Tuple, Any, Dict
from urllib.parse import parse_qs, urlparse
from fastapi import HTTPException, status
from sqlalchemy import func
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.communities.communities import Community, DEFAULT_MODERATION_SETTINGS
from src.db.communities.discussion_comments import DiscussionComment
from src.db.communities.discussions import Discussion
from src.db.courses.courses import Course
from src.db.org_invitations import InvitationStatus, OrgInvitation
from src.db.trail_runs import StatusEnum, TrailRun
from src.db.usergroup_resources import UserGroupResource
from src.db.usergroup_user import UserGroupUser
from src.db.users import AnonymousUser, APITokenUser, PublicUser, User
from src.security.api_token_utils import token_has_right
from src.security.rbac.rbac import (
    _load_applicable_roles,
    authorization_verify_org_admin_by_id,
    user_is_active_author,
)
from src.services.usergroups.windows import ugr_granting, ugu_current


URL_PATTERN = re.compile(
    r"(?:https?://|www\.)[^\s<>\"']+",
    re.IGNORECASE,
)


# Rich content (embeds) in discussions is opt-in per community. Only the node
# types below are ever accepted from the client; "youtube" additionally
# requires ``allow_rich_content`` to be enabled on the community.
BASE_NODE_TYPES = frozenset(
    {
        "doc",
        "paragraph",
        "text",
        "heading",
        "bulletList",
        "orderedList",
        "listItem",
        "codeBlock",
        "blockquote",
        "hardBreak",
        "horizontalRule",
    }
)
RICH_NODE_TYPES = frozenset({"youtube"})
# "#community" tags: an inline pointer to another community, shown as a chip
# with a hover card. Only the uuid and a display name are stored.
COMMUNITY_TAG_NODE = "communityTag"
COMMUNITY_UUID_PATTERN = re.compile(r"community_[A-Za-z0-9-]{1,64}")
MAX_COMMUNITY_TAG_NAME = 100
ALLOWED_MARK_TYPES = frozenset({"bold", "italic", "strike", "code", "link", "underline"})
ALLOWED_LINK_SCHEMES = frozenset({"http", "https", "mailto"})
YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
        "youtu.be",
        "www.youtu.be",
    }
)
YOUTUBE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_youtube_video_id(url: str) -> Optional[str]:
    """
    Return the 11-character video id when ``url`` is a YouTube watch, share,
    shorts or embed link on a known YouTube host, otherwise ``None``.
    """
    if not url or not isinstance(url, str):
        return None
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        return None

    candidate: Optional[str] = None
    path_parts = [part for part in parsed.path.split("/") if part]
    if host.endswith("youtu.be"):
        candidate = path_parts[0] if path_parts else None
    elif path_parts and path_parts[0] in ("embed", "shorts", "live", "v") and len(path_parts) > 1:
        candidate = path_parts[1]
    else:
        candidate = (parse_qs(parsed.query).get("v") or [None])[0]

    if candidate and YOUTUBE_ID_PATTERN.match(candidate):
        return candidate
    return None


def _rich_content_error(message: str, code: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"message": message, "code": code},
    )


def _walk_content_node(node: Any, allow_rich: bool, content_type: str) -> None:
    if not isinstance(node, dict):
        raise _rich_content_error(
            f"Your {content_type} contains content that is not supported.",
            "MODERATION_UNSUPPORTED_CONTENT",
        )

    node_type = node.get("type")
    if node_type in RICH_NODE_TYPES:
        if not allow_rich:
            raise _rich_content_error(
                f"Embedded media is not allowed in {content_type}s in this community.",
                "MODERATION_RICH_CONTENT_DISABLED",
            )
        if node_type == "youtube":
            src = (node.get("attrs") or {}).get("src")
            if not extract_youtube_video_id(src):
                raise _rich_content_error(
                    "Only YouTube video links can be embedded.",
                    "MODERATION_EMBED_NOT_ALLOWED",
                )
    elif node_type == COMMUNITY_TAG_NODE:
        attrs = node.get("attrs") or {}
        uuid, name = attrs.get("communityUuid"), attrs.get("name")
        if (
            not isinstance(uuid, str) or not COMMUNITY_UUID_PATTERN.fullmatch(uuid)
            or not isinstance(name, str) or len(name) > MAX_COMMUNITY_TAG_NAME
            or set(attrs) - {"communityUuid", "name"}
        ):
            raise _rich_content_error(
                f"Your {content_type} contains a community tag that is not valid.",
                "MODERATION_UNSUPPORTED_CONTENT",
            )
    elif node_type not in BASE_NODE_TYPES:
        raise _rich_content_error(
            f"Your {content_type} contains content that is not supported.",
            "MODERATION_UNSUPPORTED_CONTENT",
        )

    for mark in node.get("marks") or []:
        mark_type = mark.get("type") if isinstance(mark, dict) else None
        if mark_type not in ALLOWED_MARK_TYPES:
            raise _rich_content_error(
                f"Your {content_type} contains formatting that is not supported.",
                "MODERATION_UNSUPPORTED_CONTENT",
            )
        if mark_type == "link":
            href = (mark.get("attrs") or {}).get("href") or ""
            scheme = urlparse(str(href).strip()).scheme.lower()
            if scheme and scheme not in ALLOWED_LINK_SCHEMES:
                raise _rich_content_error(
                    f"Your {content_type} contains a link that is not allowed.",
                    "MODERATION_LINK_NOT_ALLOWED",
                )

    children = node.get("content")
    if children is None:
        return
    if not isinstance(children, list):
        raise _rich_content_error(
            f"Your {content_type} contains content that is not supported.",
            "MODERATION_UNSUPPORTED_CONTENT",
        )
    for child in children:
        _walk_content_node(child, allow_rich, content_type)


def validate_rich_content(
    content: Optional[str],
    settings: Dict[str, Any],
    content_type: str = "discussion",
) -> None:
    """
    Validate the structure of tiptap JSON content: only known node and mark
    types are accepted, and embeds are only accepted when the community has
    ``allow_rich_content`` enabled (and then only YouTube video links).

    Plain-text content (anything that is not a tiptap ``doc``) passes through.
    """
    if not content:
        return
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(parsed, dict) or parsed.get("type") != "doc":
        return

    allow_rich = bool(settings.get("allow_rich_content", False))
    _walk_content_node(parsed, allow_rich, content_type)


def get_community_settings(community: Optional[Community]) -> Dict[str, Any]:
    """Return moderation settings for a community, falling back to defaults."""
    stored = (community.moderation_settings if community else None) or {}
    merged = dict(DEFAULT_MODERATION_SETTINGS)
    merged.update({k: v for k, v in stored.items() if v is not None})
    return merged


def content_has_link(text: str) -> bool:
    if not text:
        return False
    return bool(URL_PATTERN.search(text))


def _parse_iso_datetime(value: Optional[str], *, local: bool = False) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.astimezone(timezone.utc) if local else parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (ValueError, AttributeError, OverflowError, OSError):
        return None


def utc_now_str() -> str:
    """UTC without an offset: the format stored so far, which the web and mobile apps read as UTC."""
    return str(datetime.now(timezone.utc).replace(tzinfo=None))


async def _posting_staff(
    user_id: int, community: Community, db_session: AsyncSession,
    current_user: PublicUser | AnonymousUser | APITokenUser | None,
) -> bool:
    # Moderators can change the community or remove other people's replies.
    # A token shares its author's quota, not their staff privileges.
    if isinstance(current_user, APITokenUser):
        return token_has_right(current_user, "communities", "action_update") or token_has_right(
            current_user, "communities", "action_delete"
        )
    if await authorization_verify_org_admin_by_id(user_id, community.org_id, db_session):
        return True
    for role in await _load_applicable_roles(db_session, user_id, community.org_id):
        rights = role.rights if isinstance(role.rights, dict) else (
            role.rights.model_dump() if role.rights else {}
        )
        permissions = rights.get("communities") or {}
        if permissions.get("action_update") or permissions.get("action_delete"):
            return True
    if community.course_id is None:
        return False
    course_uuid = (await db_session.execute(select(Course.course_uuid).where(
        Course.id == community.course_id, Course.org_id == community.org_id
    ))).scalar_one_or_none()
    return bool(course_uuid) and await user_is_active_author(user_id, course_uuid, db_session)


async def _waive_account_age(user_id: int, community: Community, db_session: AsyncSession) -> bool:
    invited = select(OrgInvitation.id).where(
        OrgInvitation.org_id == community.org_id,
        OrgInvitation.accepted_user_id == user_id,
        OrgInvitation.status == InvitationStatus.ACCEPTED.value,
    )
    if (await db_session.execute(invited.limit(1))).first():
        return True

    # Even a members-only course can be self-service. Require a current
    # group grant as well as an enrollment.
    enrolled = (
        select(TrailRun.id)
        .join(Course, Course.id == TrailRun.course_id)
        .join(UserGroupResource, UserGroupResource.resource_uuid == Course.course_uuid)
        .join(UserGroupUser, UserGroupUser.usergroup_id == UserGroupResource.usergroup_id)
        .where(
            TrailRun.user_id == user_id,
            TrailRun.org_id == community.org_id,
            TrailRun.status.in_([StatusEnum.STATUS_IN_PROGRESS, StatusEnum.STATUS_COMPLETED]),
            Course.org_id == community.org_id,
            Course.public == False,  # noqa: E712
            Course.published == True,  # noqa: E712
            UserGroupResource.org_id == community.org_id,
            UserGroupUser.org_id == community.org_id,
            UserGroupUser.user_id == user_id,
            ugr_granting(),
            ugu_current(),
        )
    )
    if community.course_id is not None:
        enrolled = enrolled.where(Course.id == community.course_id)
    return (await db_session.execute(enrolled.limit(1))).first() is not None


async def _posting_times(
    db_session: AsyncSession, community_id: int, user_id: int, reply: bool, earliest: str
) -> list[datetime]:
    if reply:
        query = select(DiscussionComment.creation_date).join(
            Discussion, Discussion.id == DiscussionComment.discussion_id
        ).where(
            Discussion.community_id == community_id,
            DiscussionComment.author_id == user_id,
            DiscussionComment.creation_date >= earliest,
        )
    else:
        query = select(Discussion.creation_date).where(
            Discussion.community_id == community_id,
            Discussion.author_id == user_id,
            Discussion.creation_date >= earliest,
        )
    dates = (await db_session.execute(query)).scalars()
    return [dt for value in dates if (dt := _parse_iso_datetime(value)) is not None]


async def enforce_posting_limits(
    user_id: int,
    community: Optional[Community],
    db_session: AsyncSession,
    *,
    current_user: PublicUser | AnonymousUser | APITokenUser | None = None,
    kind: Literal["discussion", "reply", "edit"] = "discussion",
) -> None:
    """Run after the participation check, in the transaction that writes the post."""
    if not community:
        return

    settings = get_community_settings(community)
    reply = kind == "reply"
    cap_key = "max_replies_per_day" if reply else "max_posts_per_day"
    # Slow mode spaces out new discussions only: replies have their own cap.
    slow_mode_seconds = int(settings["slow_mode_seconds"] or 0) if kind == "discussion" else 0
    # Editing doesn't create a new post or change its creation time.
    daily_limit = 0 if kind == "edit" else int(settings[cap_key] or 0)
    min_account_age_days = int(settings.get("min_account_age_days", 0) or 0)
    require_email_verified = bool(settings.get("require_email_verified", False))

    if not (slow_mode_seconds > 0 or daily_limit > 0 or min_account_age_days > 0 or require_email_verified):
        return

    if await _posting_staff(user_id, community, db_session, current_user):
        return

    account = select(User.creation_date, User.email_verified).where(User.id == user_id)
    if slow_mode_seconds > 0 or daily_limit > 0:
        # Serialize this author's check and insert, including concurrent replies
        # on different threads. FOR NO KEY UPDATE allows foreign key checks.
        account = account.with_for_update(key_share=True)
    user = (await db_session.execute(account)).first()
    now = datetime.now(timezone.utc)

    if require_email_verified and user is not None and not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "message": "You must verify your email before posting in this community.",
                "code": "MODERATION_EMAIL_UNVERIFIED",
            },
        )

    if min_account_age_days > 0 and user is not None:
        # Signup stores the server's local datetime without an offset.
        created = _parse_iso_datetime(user.creation_date, local=True)
        if created and (now - created).days < min_account_age_days and not await _waive_account_age(
            user_id, community, db_session
        ):
            age = "24 hours" if min_account_age_days == 1 else f"{min_account_age_days} days"
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": f"Your account must be at least {age} old to post here.",
                    "code": "MODERATION_ACCOUNT_TOO_NEW",
                },
            )

    if slow_mode_seconds <= 0 and daily_limit <= 0:
        return

    cutoff = now - timedelta(days=1)
    # Timestamps are strings. Allow a day for UTC offsets, then compare instants.
    try:
        since = min(cutoff, now - timedelta(seconds=slow_mode_seconds))
        earliest = (since.date() - timedelta(days=1)).isoformat()
    except OverflowError:
        earliest = ""
    recent = await _posting_times(db_session, community.id, user_id, reply, earliest)
    if slow_mode_seconds > 0:
        latest = max(recent, default=None)
        if latest and (now - latest).total_seconds() < slow_mode_seconds:
            wait = ceil(slow_mode_seconds - (now - latest).total_seconds())
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "message": f"Slow mode is on. Try again in {wait} second(s).",
                    "code": "MODERATION_SLOW_MODE",
                    "wait_seconds": wait,
                },
            )

    if daily_limit > 0 and sum(dt > cutoff for dt in recent) >= daily_limit:
        item = "replies" if reply else "new discussions"
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "message": f"You've reached this community's 24-hour limit for {item} ({daily_limit}).",
                "code": "MODERATION_DAILY_LIMIT",
            },
        )


# This much from one account is worth a look, whatever the community's own limits. Three days for discussions, so
# someone who posts just under a daily limit is noticed too.
BURST_DISCUSSIONS, BURST_DISCUSSIONS_WINDOW = 5, timedelta(days=3)
BURST_REPLIES, BURST_REPLIES_WINDOW = 40, timedelta(days=1)


async def posting_burst(
    user_id: int,
    community: Community,
    db_session: AsyncSession,
    *,
    current_user: PublicUser | AnonymousUser | APITokenUser | None = None,
    reply: bool = False,
) -> int:
    """How many posts this author made here lately, if it's a burst. 0 otherwise, and for moderators."""
    enough, window = (
        (BURST_REPLIES, BURST_REPLIES_WINDOW) if reply else (BURST_DISCUSSIONS, BURST_DISCUSSIONS_WINDOW)
    )
    cutoff = datetime.now(timezone.utc) - window
    earliest = (cutoff.date() - timedelta(days=1)).isoformat()
    recent = await _posting_times(db_session, community.id, user_id, reply, earliest)
    count = sum(dt > cutoff for dt in recent)
    if count < enough:
        return 0
    return 0 if await _posting_staff(user_id, community, db_session, current_user) else count


async def enforce_auto_lock(
    discussion: Discussion,
    community: Optional[Community],
    db_session: AsyncSession,
) -> None:
    """
    Lazily lock a discussion if it has been inactive longer than
    ``auto_lock_days``: no new comment and no change to the discussion itself
    (such as an edit or a moderator reopening it). Mutates and commits the
    discussion in place.
    """
    if discussion.is_locked or not community:
        return
    settings = get_community_settings(community)
    auto_lock_days = int(settings.get("auto_lock_days", 0) or 0)
    if auto_lock_days <= 0:
        return
    reference = _parse_iso_datetime(discussion.update_date) or _parse_iso_datetime(discussion.creation_date)
    if reference is None:
        return
    last_comment = _parse_iso_datetime((await db_session.execute(
        select(func.max(DiscussionComment.creation_date)).where(DiscussionComment.discussion_id == discussion.id)
    )).scalar())
    if last_comment is not None:
        reference = max(reference, last_comment)
    if datetime.now(timezone.utc) - reference >= timedelta(days=auto_lock_days):
        discussion.is_locked = True
        db_session.add(discussion)
        await db_session.commit()
        await db_session.refresh(discussion)


def extract_text_from_tiptap(node: Any) -> str:
    """
    Recursively extract plain text from tiptap JSON content.
    """
    if not node:
        return ""

    if isinstance(node, str):
        return node

    if isinstance(node, dict):
        if node.get("type") == "text":
            return node.get("text", "")
        # A community tag's display name is free text too: moderate it.
        if node.get("type") == COMMUNITY_TAG_NODE:
            name = (node.get("attrs") or {}).get("name")
            return name if isinstance(name, str) else ""

        # Recursively process content array
        content = node.get("content", [])
        if isinstance(content, list):
            return " ".join(extract_text_from_tiptap(child) for child in content)

    return ""


def parse_content_for_moderation(content: str) -> str:
    """
    Parse content and extract text for moderation.
    Handles both plain text and tiptap JSON format.
    """
    if not content:
        return ""

    # Try to parse as JSON (tiptap format)
    try:
        parsed = json.loads(content)
        if isinstance(parsed, dict) and parsed.get("type") == "doc":
            return extract_text_from_tiptap(parsed)
    except (json.JSONDecodeError, TypeError):
        pass

    # Return as-is for plain text
    return content


def check_content_moderation(
    content: str,
    moderation_words: List[str],
) -> Tuple[bool, Optional[str]]:
    """
    Check if content contains any moderation words.

    Returns:
        Tuple of (is_clean, matched_word)
        - is_clean: True if content passes moderation, False if blocked
        - matched_word: The word that was matched (if blocked), None otherwise
    """
    if not moderation_words or not content:
        return True, None

    # Normalize content for checking (lowercase)
    content_lower = content.lower()

    for word in moderation_words:
        if not word:
            continue

        word_lower = word.lower().strip()

        # Check for word boundary matches to avoid false positives
        # This will match the word as a standalone word or part of a larger word
        pattern = re.compile(re.escape(word_lower), re.IGNORECASE)
        if pattern.search(content_lower):
            return False, word

    return True, None


async def validate_content_for_community(
    content: str,
    community_id: int,
    db_session: AsyncSession,
    content_type: str = "content",
    *,
    max_length: int = 0,
    min_length: int = 0,
    block_links: bool = False,
) -> None:
    """
    Validate content against community moderation rules.
    Raises HTTPException if content is blocked.
    """
    statement = select(Community).where(Community.id == community_id)
    community = (await db_session.execute(statement)).scalars().first()

    if not community:
        return

    text_content = parse_content_for_moderation(content)

    if min_length and len(text_content.strip()) < min_length:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": f"Your {content_type} is too short (minimum {min_length} characters).",
                "code": "MODERATION_TOO_SHORT",
            },
        )

    if max_length and len(text_content) > max_length:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": f"Your {content_type} is too long (maximum {max_length} characters).",
                "code": "MODERATION_TOO_LONG",
            },
        )

    if block_links and content_has_link(text_content):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": f"Links are not allowed in {content_type} in this community.",
                "code": "MODERATION_LINKS_BLOCKED",
            },
        )

    moderation_words = community.moderation_words or []
    if moderation_words:
        is_clean, _matched_word = check_content_moderation(text_content, moderation_words)
        if not is_clean:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "message": f"Your {content_type} contains content that is not allowed in this community.",
                    "code": "MODERATION_BLOCKED",
                },
            )


async def validate_discussion_content(
    title: str,
    content: str,
    community_id: int,
    db_session: AsyncSession,
) -> None:
    """
    Validate both title and content of a discussion.
    """
    statement = select(Community).where(Community.id == community_id)
    community = (await db_session.execute(statement)).scalars().first()
    settings = get_community_settings(community)
    block_links = bool(settings.get("block_links", False))
    min_post = int(settings.get("min_post_length", 0) or 0)
    max_post = int(settings.get("max_post_length", 0) or 0)

    await validate_content_for_community(
        title, community_id, db_session, content_type="discussion title",
        block_links=block_links,
    )

    if content:
        validate_rich_content(content, settings, content_type="discussion")
        await validate_content_for_community(
            content, community_id, db_session, content_type="discussion",
            min_length=min_post,
            max_length=max_post,
            block_links=block_links,
        )


async def validate_comment_content(
    content: str,
    community_id: int,
    db_session: AsyncSession,
) -> None:
    """
    Validate comment/reply content.
    """
    statement = select(Community).where(Community.id == community_id)
    community = (await db_session.execute(statement)).scalars().first()
    settings = get_community_settings(community)

    validate_rich_content(content, settings, content_type="reply")
    await validate_content_for_community(
        content, community_id, db_session, content_type="reply",
        max_length=int(settings.get("max_comment_length", 0) or 0),
        block_links=bool(settings.get("block_links", False)),
    )
