"""
Regression tests for Google OAuth avatar refresh on sign-in.

Google's userinfo ``picture`` URL (``https://lh3.googleusercontent.com/...``)
is signed and expires. The URL stored in ``avatar_image`` when the account is
created eventually 404s, and because ``signWithGoogle`` only assigned
``avatar_image`` inside the new-user branch, the dead URL stayed forever.
"""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import Request
from sqlmodel import select

from src.db.users import User
from src.services.auth.utils import signWithGoogle

STALE_GOOGLE_AVATAR = "https://lh3.googleusercontent.com/a-/stale-signature=s96-c"
FRESH_GOOGLE_AVATAR = "https://lh3.googleusercontent.com/a-/fresh-signature=s96-c"


@pytest.fixture
def mock_request():
    scope = {
        "type": "http",
        "method": "POST",
        "headers": [],
        "client": ("127.0.0.1", 0),
    }
    return Request(scope)


async def _create_user(db, **overrides):
    values = dict(
        id=77,
        username="googler",
        first_name="Goo",
        last_name="Gler",
        email="googler@test.com",
        password="",
        user_uuid="user_googler",
        email_verified=True,
        signup_method="google",
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    values.update(overrides)
    user = User(**values)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def _google_sign_in(db, mock_request, user, google_payload):
    payload = {"email": user.email, "email_verified": True, **google_payload}
    with patch(
        "src.services.auth.utils.get_google_user_info",
        new=AsyncMock(return_value=payload),
    ), patch("src.services.auth.utils.update_login_info", return_value=None):
        return await signWithGoogle(
            mock_request,
            access_token="google_access_token",
            email=user.email,
            org_id=None,
            current_user=None,
            db_session=db,
        )


async def _reload_user(db, user_id):
    db.expire_all()
    return (await db.execute(select(User).where(User.id == user_id))).scalars().first()


@pytest.mark.asyncio
async def test_existing_user_stale_google_avatar_is_refreshed_on_sign_in(
    db, mock_request
):
    """A dead Google-hosted avatar URL is replaced by the fresh URL Google
    returns on the next sign-in, and the new URL is committed."""
    user = await _create_user(db, avatar_image=STALE_GOOGLE_AVATAR)
    commit = AsyncMock(wraps=db.commit)
    db.commit = commit

    result = await _google_sign_in(
        db, mock_request, user, {"picture": FRESH_GOOGLE_AVATAR}
    )

    assert user.avatar_image == FRESH_GOOGLE_AVATAR
    assert result.avatar_image == FRESH_GOOGLE_AVATAR
    assert commit.await_count == 1
    stored = await _reload_user(db, user.id)
    assert stored.avatar_image == FRESH_GOOGLE_AVATAR


@pytest.mark.asyncio
async def test_existing_user_without_avatar_takes_google_picture(db, mock_request):
    """An account with no avatar yet picks up the Google profile photo."""
    user = await _create_user(db, avatar_image="")

    result = await _google_sign_in(
        db, mock_request, user, {"picture": FRESH_GOOGLE_AVATAR}
    )

    assert result.avatar_image == FRESH_GOOGLE_AVATAR
    stored = await _reload_user(db, user.id)
    assert stored.avatar_image == FRESH_GOOGLE_AVATAR


@pytest.mark.asyncio
async def test_existing_user_keeps_avatar_when_google_omits_picture(
    db, mock_request
):
    """Google omitting ``picture`` must not wipe the stored avatar."""
    user = await _create_user(db, avatar_image=STALE_GOOGLE_AVATAR)

    await _google_sign_in(db, mock_request, user, {})

    stored = await _reload_user(db, user.id)
    assert stored.avatar_image == STALE_GOOGLE_AVATAR


@pytest.mark.asyncio
async def test_existing_user_local_avatar_is_not_overwritten(db, mock_request):
    """A manually uploaded avatar (stored as a bare filename) is kept."""
    user = await _create_user(db, avatar_image="7f0c9c2e_avatar.png")

    await _google_sign_in(
        db, mock_request, user, {"picture": FRESH_GOOGLE_AVATAR}
    )

    stored = await _reload_user(db, user.id)
    assert stored.avatar_image == "7f0c9c2e_avatar.png"


@pytest.mark.asyncio
@pytest.mark.parametrize("custom_avatar", [
    "https://cdn.example.com/avatars/custom.png",
    "https://notgoogleusercontent.com/photo.jpg",
    "https://[broken",
])
async def test_existing_user_other_external_avatar_is_not_overwritten(
    db, mock_request, custom_avatar
):
    """Leave other or unrecognizable URLs intact without interrupting sign-in."""
    user = await _create_user(db, avatar_image=custom_avatar)

    await _google_sign_in(
        db, mock_request, user, {"picture": FRESH_GOOGLE_AVATAR}
    )

    stored = await _reload_user(db, user.id)
    assert stored.avatar_image == custom_avatar


@pytest.mark.asyncio
async def test_existing_user_legacy_ggpht_and_whitespace_avatars_refresh_and_bust_cache(
    db, mock_request
):
    """Legacy ggpht.com Google avatar URLs and whitespace-only values are
    refreshed, and the /users/session cache is invalidated."""
    user = await _create_user(
        db, avatar_image="https://lh3.ggpht.com/-legacy/photo.jpg"
    )
    with patch("src.routers.users._invalidate_session_cache") as bust_cache:
        await _google_sign_in(
            db, mock_request, user, {"picture": f"  {FRESH_GOOGLE_AVATAR}  "}
        )
        bust_cache.assert_called_once_with(user.id)

    stored = await _reload_user(db, user.id)
    assert stored.avatar_image == FRESH_GOOGLE_AVATAR

    # Whitespace-only stored value also counts as empty and gets filled.
    user.avatar_image = "   "
    db.add(user)
    await db.commit()
    await _google_sign_in(db, mock_request, user, {"picture": FRESH_GOOGLE_AVATAR})
    assert (await _reload_user(db, user.id)).avatar_image == FRESH_GOOGLE_AVATAR


@pytest.mark.asyncio
async def test_unchanged_or_invalid_google_picture_skips_write_and_cache_bust(
    db, mock_request
):
    """An unchanged Google URL or a non-HTTP picture string makes no DB write."""
    user = await _create_user(db, avatar_image=FRESH_GOOGLE_AVATAR)
    commit = AsyncMock(wraps=db.commit)
    db.commit = commit

    with patch("src.routers.users._invalidate_session_cache") as bust_cache:
        await _google_sign_in(db, mock_request, user, {"picture": FRESH_GOOGLE_AVATAR})
        await _google_sign_in(db, mock_request, user, {"picture": "javascript:alert(1)"})
        await _google_sign_in(db, mock_request, user, {"picture": "https://[broken"})
        await _google_sign_in(db, mock_request, user, {"picture": "https://lh3.googleusercontent.com:bad/photo"})
        await _google_sign_in(db, mock_request, user, {"picture": 12345})
        await _google_sign_in(db, mock_request, user, {"picture": "   "})
        bust_cache.assert_not_called()

    assert commit.await_count == 0
    assert (await _reload_user(db, user.id)).avatar_image == FRESH_GOOGLE_AVATAR
