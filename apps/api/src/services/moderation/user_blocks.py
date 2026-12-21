"""Blocking people.

A block is one direction and spans every org: when A blocks B, A no longer
sees B's discussions, replies or group messages, neither can start or
continue a direct message with the other, the messaging directory hides each
from the other, and B's actions stop notifying A.

The read filters are a ``NOT IN`` over ``user_block`` rows of one blocker
(indexed on ``blocker_user_id``), so lists stay one query.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.moderation import UserBlock
from src.db.users import User


class UserBlockCreate(BaseModel):
    user_uuid: str = Field(min_length=1, max_length=100)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def user_card(user: User) -> dict:
    return {
        "user_uuid": user.user_uuid,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "avatar_image": user.avatar_image or "",
    }


# ---------------------------------------------------------------------------
# Query filters
# ---------------------------------------------------------------------------


def blocked_by(viewer_id: int):
    """Ids the viewer blocked, as a subquery."""
    return select(UserBlock.blocked_user_id).where(UserBlock.blocker_user_id == viewer_id)


def blockers_of(user_id: int):
    """Ids of people who blocked this user, as a subquery."""
    return select(UserBlock.blocker_user_id).where(UserBlock.blocked_user_id == user_id)


def not_blocked_by(column, viewer_id: int):
    """``column`` (an author id) is not someone the viewer blocked. A null
    author (a deleted account, an agent) always passes."""
    return or_(column.is_(None), column.not_in(blocked_by(viewer_id)))


async def is_blocked_either_way(a: int, b: int, db: AsyncSession) -> bool:
    row = (await db.execute(
        select(UserBlock.id).where(or_(
            (UserBlock.blocker_user_id == a) & (UserBlock.blocked_user_id == b),
            (UserBlock.blocker_user_id == b) & (UserBlock.blocked_user_id == a),
        )).limit(1)
    )).first()
    return row is not None


async def blocked_pairs(pairs: set[tuple[int, int]], db: AsyncSession) -> set[tuple[int, int]]:
    """The (blocker, blocked) pairs among ``pairs`` that are blocks."""
    if not pairs:
        return set()
    blockers = {a for a, _ in pairs}
    blocked = {b for _, b in pairs}
    rows = (await db.execute(
        select(UserBlock.blocker_user_id, UserBlock.blocked_user_id).where(
            UserBlock.blocker_user_id.in_(blockers),  # type: ignore[attr-defined]
            UserBlock.blocked_user_id.in_(blocked),  # type: ignore[attr-defined]
        )
    )).all()
    return {(a, b) for a, b in rows} & pairs


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


async def block_user(body: UserBlockCreate, user: User, db: AsyncSession) -> tuple[dict, bool]:
    """Block someone. Returns the block and whether it is new."""
    target = (await db.execute(select(User).where(User.user_uuid == body.user_uuid))).scalars().first()
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == user.id:
        raise HTTPException(status_code=400, detail="You can't block yourself")
    existing = (await db.execute(select(UserBlock).where(
        UserBlock.blocker_user_id == user.id, UserBlock.blocked_user_id == target.id
    ))).scalars().first()
    if existing is not None:
        return {"user_uuid": target.user_uuid, "creation_date": existing.creation_date}, False
    block = UserBlock(blocker_user_id=user.id, blocked_user_id=target.id, creation_date=now_iso())
    db.add(block)
    try:
        await db.commit()
    except IntegrityError:
        # The same block landed from another request (a double tap).
        await db.rollback()
        return await block_user(body, user, db)
    return {"user_uuid": target.user_uuid, "creation_date": block.creation_date}, True


async def unblock_user(user_uuid: str, user: User, db: AsyncSession) -> None:
    """Remove a block. Unknown people and missing blocks are a no-op."""
    target_id = (await db.execute(select(User.id).where(User.user_uuid == user_uuid))).scalars().first()
    if target_id is None:
        return
    block = (await db.execute(select(UserBlock).where(
        UserBlock.blocker_user_id == user.id, UserBlock.blocked_user_id == target_id
    ))).scalars().first()
    if block is not None:
        await db.delete(block)
        await db.commit()


async def list_blocks(user: User, db: AsyncSession) -> dict:
    rows = (await db.execute(
        select(UserBlock, User)
        .join(User, User.id == UserBlock.blocked_user_id)
        .where(UserBlock.blocker_user_id == user.id)
        .order_by(UserBlock.id.desc())  # type: ignore[union-attr]
    )).all()
    return {"items": [{"user": user_card(u), "creation_date": b.creation_date} for b, u in rows]}
