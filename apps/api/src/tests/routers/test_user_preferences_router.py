"""Router + service tests for the user interface preferences
(/users/me/preferences, src/services/users/preferences.py)."""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlmodel import select

from src.core.events.database import get_db_session
from src.db.users import APITokenUser, PublicUser, User, UserRead
from src.routers.users import router as users_router
from src.security.auth import get_authenticated_user, get_current_user
from src.services.users.preferences import preferences_from

URL = "/api/v1/users/me/preferences"


@pytest.fixture
def app(db, admin_user):
    app = FastAPI()
    app.include_router(users_router, prefix="/api/v1/users")
    app.dependency_overrides[get_db_session] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: admin_user
    app.dependency_overrides[get_authenticated_user] = lambda: admin_user
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _stored(db, user_id):
    db.expire_all()
    user = (await db.execute(select(User).where(User.id == user_id))).scalars().first()
    return user.ui_preferences


class TestPreferences:
    async def test_unset_by_default(self, client):
        res = await client.get(URL)
        assert res.status_code == 200
        assert res.json() == {"theme": None, "accessibility": None}

    async def test_set_theme_round_trip_and_invalidates_session(self, client, db, admin_user):
        with patch("src.routers.users._invalidate_session_cache") as invalidate:
            res = await client.put(URL, json={"theme": "dark"})
        assert res.status_code == 200
        assert res.json() == {"theme": "dark", "accessibility": None}
        invalidate.assert_called_once_with(admin_user.id)
        assert (await client.get(URL)).json() == {"theme": "dark", "accessibility": None}
        assert await _stored(db, admin_user.id) == {"theme": "dark"}

        # Back to light.
        res = await client.put(URL, json={"theme": "light"})
        assert res.json()["theme"] == "light"

    async def test_partial_update_keeps_other_keys(self, client, db, admin_user):
        user = (await db.execute(select(User).where(User.id == admin_user.id))).scalars().first()
        user.ui_preferences = {"theme": "dark", "future": 1}
        db.add(user)
        await db.commit()
        # An empty body changes nothing.
        res = await client.put(URL, json={})
        assert res.json() == {"theme": "dark", "accessibility": None}
        assert await _stored(db, admin_user.id) == {"theme": "dark", "future": 1}

    async def test_rejects_unknown_theme(self, client):
        res = await client.put(URL, json={"theme": "system"})
        assert res.status_code == 422

    async def test_api_tokens_have_no_preferences(self, app, client):
        token = APITokenUser(org_id=1, created_by_user_id=1)
        app.dependency_overrides[get_authenticated_user] = lambda: token
        assert (await client.get(URL)).status_code == 403
        assert (await client.put(URL, json={"theme": "dark"})).status_code == 403

    async def test_missing_user_is_404(self, app, client):
        ghost = PublicUser(
            id=999, username="ghost", first_name="G", last_name="H",
            email="ghost@test.com", user_uuid="user_ghost",
        )
        app.dependency_overrides[get_authenticated_user] = lambda: ghost
        assert (await client.get(URL)).status_code == 404
        assert (await client.put(URL, json={"theme": "dark"})).status_code == 404

    async def test_session_user_carries_preferences(self, client, db, admin_user):
        await client.put(URL, json={"theme": "dark"})
        db.expire_all()
        user = (await db.execute(select(User).where(User.id == admin_user.id))).scalars().first()
        assert UserRead.model_validate(user).ui_preferences == {"theme": "dark"}


FULL_A11Y = {
    "enabled": True,
    "textScale": 125,
    "highContrast": True,
    "reduceMotion": True,
    "strongFocus": True,
    "font": "legible",
    "textSpacing": False,
    "underlineLinks": True,
    "largeTargets": True,
    "largeCursor": False,
    "readingGuide": True,
    "disableSingleKeyShortcuts": True,
    "captions": True,
    "stopAutoplay": True,
}


class TestAccessibilityPreferences:
    async def test_round_trip_in_camel_case(self, client, db, admin_user):
        with patch("src.routers.users._invalidate_session_cache") as invalidate:
            res = await client.put(URL, json={"accessibility": FULL_A11Y})
        assert res.status_code == 200
        assert res.json() == {"theme": None, "accessibility": FULL_A11Y}
        invalidate.assert_called_once_with(admin_user.id)
        assert (await client.get(URL)).json()["accessibility"] == FULL_A11Y
        # Stored exactly as the web reads it back from the session.
        assert await _stored(db, admin_user.id) == {"accessibility": FULL_A11Y}

    async def test_partial_setup_is_stored_whole_with_defaults(self, client, db, admin_user):
        res = await client.put(URL, json={"accessibility": {"enabled": True, "captions": True, "future": 1}})
        body = res.json()["accessibility"]
        assert body["enabled"] is True and body["captions"] is True
        assert body["textScale"] == 100 and body["font"] == "default" and body["highContrast"] is False
        stored = (await _stored(db, admin_user.id))["accessibility"]
        assert stored == body
        assert "future" not in stored

    async def test_snake_case_is_accepted(self, client):
        res = await client.put(URL, json={"accessibility": {"enabled": True, "text_scale": 150, "high_contrast": True}})
        assert res.status_code == 200
        body = res.json()["accessibility"]
        assert body["textScale"] == 150 and body["highContrast"] is True

    async def test_theme_and_accessibility_are_independent(self, client, db, admin_user):
        await client.put(URL, json={"theme": "dark"})
        await client.put(URL, json={"accessibility": FULL_A11Y})
        assert (await client.get(URL)).json() == {"theme": "dark", "accessibility": FULL_A11Y}
        await client.put(URL, json={"theme": "light"})
        assert (await client.get(URL)).json()["accessibility"] == FULL_A11Y

    async def test_null_clears_the_setup(self, client, db, admin_user):
        await client.put(URL, json={"accessibility": FULL_A11Y})
        res = await client.put(URL, json={"accessibility": None})
        assert res.json()["accessibility"] is None
        assert await _stored(db, admin_user.id) == {"accessibility": None}

    @pytest.mark.parametrize(
        "bad",
        [
            {"textScale": 175},
            {"textScale": "125"},
            {"font": "comic"},
            {"enabled": "maybe"},
            "on",
        ],
    )
    async def test_rejects_invalid_values(self, client, bad):
        res = await client.put(URL, json={"accessibility": bad})
        assert res.status_code == 422


class TestPreferencesStayPrivate:
    """Accessible mode can hint at a disability: only its owner reads it."""

    async def _edit(self, app, client, db, user, actor):
        row = (await db.execute(select(User).where(User.id == user.id))).scalars().first()
        row.ui_preferences = {"accessibility": FULL_A11Y}
        db.add(row)
        await db.commit()
        app.dependency_overrides[get_current_user] = lambda: actor
        body = {"username": user.username, "email": user.email, "first_name": "New", "last_name": user.last_name}
        with patch("src.services.users.users.rbac_check", new=AsyncMock()), \
                patch("src.services.users.users._check_org_admin_can_edit_account", new=AsyncMock()), \
                patch("src.routers.users._invalidate_session_cache"):
            res = await client.put(f"/api/v1/users/{user.id}", json=body)
        assert res.status_code == 200, res.text
        assert res.json()["first_name"] == "New"
        # Hidden from the response, never erased from the account.
        assert await _stored(db, user.id) == {"accessibility": FULL_A11Y}
        return res.json()["ui_preferences"]

    async def test_an_admin_editing_a_member_does_not_see_them(self, app, client, db, admin_user, regular_user):
        assert await self._edit(app, client, db, regular_user, admin_user) is None

    async def test_the_owner_still_gets_their_own(self, app, client, db, regular_user):
        assert await self._edit(app, client, db, regular_user, regular_user) == {"accessibility": FULL_A11Y}


class TestPreferencesFrom:
    def test_invalid_blobs_read_as_unset(self):
        assert preferences_from(None).theme is None
        assert preferences_from("dark").theme is None
        assert preferences_from({"theme": "neon"}).theme is None
        assert preferences_from({"theme": "dark"}).theme == "dark"

    def test_accessibility_blobs(self):
        assert preferences_from({}).accessibility is None
        assert preferences_from({"accessibility": "on"}).accessibility is None
        # A stored blob that no longer validates reads as unset, never a 500.
        assert preferences_from({"accessibility": {"textScale": 999}}).accessibility is None
        parsed = preferences_from({"accessibility": FULL_A11Y}).accessibility
        assert parsed is not None and parsed.text_scale == 125 and parsed.font == "legible"
        assert parsed.model_dump(by_alias=True) == FULL_A11Y
