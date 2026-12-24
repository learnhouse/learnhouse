"""Per-user interface preferences (theme, favorites…), stored on ``user.ui_preferences``.

The blob is private to its owner: it is read and written only through the
``/users/me/preferences`` endpoints. The user's session carries it too, except
the favorites.
"""

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.users import (
    MAX_FAVORITES,
    PublicUser,
    SidebarFavorite,
    User,
    UserPreferences,
    UserPreferencesUpdate,
)
from src.security.session_context import held_org_id


def _favorites_from(raw: object) -> list[SidebarFavorite]:
    favorites: list[SidebarFavorite] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            favorites.append(SidebarFavorite.model_validate(item))
        except ValidationError:
            continue
    return favorites[:MAX_FAVORITES]


def preferences_from(raw: object) -> UserPreferences:
    """The modelled preferences in a stored blob; anything invalid reads as unset."""
    if not isinstance(raw, dict):
        return UserPreferences()
    theme = raw.get("theme")
    return UserPreferences(
        theme=theme if theme in ("light", "dark") else None,
        favorites=_favorites_from(raw.get("favorites")),
    )


def _narrowed(preferences: UserPreferences) -> UserPreferences:
    """What this session may see: one held to an org gets that org's favorites."""
    held = held_org_id()
    if held is not None:
        preferences.favorites = [f for f in preferences.favorites if f.org_id == held]
    return preferences


async def _load_user(db_session: AsyncSession, current_user: PublicUser) -> User:
    user = (
        await db_session.execute(select(User).where(User.id == current_user.id))
    ).scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


async def get_user_preferences(
    db_session: AsyncSession, current_user: PublicUser
) -> UserPreferences:
    user = await _load_user(db_session, current_user)
    return _narrowed(preferences_from(user.ui_preferences))


async def update_user_preferences(
    db_session: AsyncSession,
    current_user: PublicUser,
    update: UserPreferencesUpdate,
) -> UserPreferences:
    user = await _load_user(db_session, current_user)
    stored = dict(user.ui_preferences) if isinstance(user.ui_preferences, dict) else {}
    changes = update.model_dump(exclude_unset=True)
    held = held_org_id()
    if held is not None and changes.get("favorites") is not None:
        # The list came from a session that only sees this org's favorites, so
        # it replaces those and leaves the other orgs' alone.
        others = [f.model_dump() for f in _favorites_from(stored.get("favorites")) if f.org_id != held]
        sent = [f for f in changes["favorites"] if f["org_id"] == held]
        changes["favorites"] = (others + sent)[-MAX_FAVORITES:]
    stored.update(changes)
    user.ui_preferences = stored
    flag_modified(user, "ui_preferences")
    db_session.add(user)
    await db_session.commit()
    return _narrowed(preferences_from(stored))
