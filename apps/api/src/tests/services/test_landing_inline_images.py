"""Inline (data URL) images in classic landing configs are stored as files
before conversion, so the converted page keeps them
(src/services/landing/inline_images.py, migrate_legacy, import_legacy)."""

import base64
import copy
import json
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.landing_pages import LandingLegacyBackup, LandingPage
from src.db.organization_config import OrganizationConfig
from src.services.landing import inline_images, service
from src.services.landing import migrate_legacy as mig

NOW = str(datetime.now())
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def _data_url(raw: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def _legacy(image: str) -> dict:
    return {
        "enabled": True,
        "sections": [
            {"type": "hero", "title": "Hero", "background": {"type": "image", "image": image},
             "heading": {"text": "Hi", "color": "#ffffff"}, "subheading": {"text": "Sub", "color": "#eeeeee"}, "buttons": []},
        ],
    }


@pytest.fixture
def upload():
    with patch.object(inline_images, "upload_content", new=AsyncMock()) as mock, \
            patch.object(inline_images, "get_media_base_url", return_value="https://media.example.com"):
        yield mock


# ─── the helper ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value", [
    "https://example.com/a.png",
    "data:image/svg+xml;base64," + base64.b64encode(b"<svg/>").decode(),
    "data:image/png;base64,not base64!",
    _data_url(b"plain text, not an image"),
    "data:text/plain;base64,aGk=",
])
def test_decode_only_takes_real_raster_images(value):
    assert inline_images._decode(value) is None


def test_decode_reads_the_bytes_and_extension():
    assert inline_images._decode(_data_url(PNG)) == (PNG, "png")
    assert inline_images._decode(_data_url(JPEG, "image/JPEG")) == (JPEG, "jpg")


def test_decode_refuses_oversized_images(monkeypatch):
    monkeypatch.setattr(inline_images, "MAX_IMAGE_BYTES", 8)
    assert inline_images._decode(_data_url(PNG)) is None


def test_media_url_is_relative_without_a_media_host():
    with patch.object(inline_images, "get_media_base_url", return_value=""):
        assert inline_images.landing_media_url("org_x", "f.png") == "/content/orgs/org_x/landing/f.png"


async def test_inline_images_are_stored_and_replaced(upload):
    landing = _legacy(_data_url(PNG))
    landing["sections"].append({"type": "text-and-image", "image": {"url": _data_url(JPEG, "image/jpeg"), "alt": ""}, "tags": ["a", 1]})
    out = await inline_images.externalize_inline_images(landing, "org_x")

    assert upload.await_count == 2
    stored = {c.args[4]: c.args[3] for c in upload.await_args_list}
    assert all(c.args[:3] == ("landing", "orgs", "org_x") for c in upload.await_args_list)
    hero = out["sections"][0]["background"]["image"]
    side = out["sections"][1]["image"]["url"]
    assert hero.startswith("https://media.example.com/content/orgs/org_x/landing/") and hero.endswith("_landing.png")
    assert side.endswith("_landing.jpg")
    assert stored[hero.rsplit("/", 1)[1]] == PNG and stored[side.rsplit("/", 1)[1]] == JPEG
    assert out["sections"][1]["tags"] == ["a", 1]
    # The input is left as it was.
    assert landing["sections"][0]["background"]["image"].startswith("data:")


async def test_values_that_are_not_images_or_fail_to_store_stay(upload):
    bad = _data_url(b"not an image at all")
    assert await inline_images.externalize_inline_images(_legacy(bad), "org_x") == _legacy(bad)
    assert upload.await_count == 0

    upload.side_effect = RuntimeError("storage down")
    good = _data_url(PNG)
    assert await inline_images.externalize_inline_images(_legacy(good), "org_x") == _legacy(good)


# ─── the one-time migration ───────────────────────────────────────────────────


@pytest.fixture
def factory(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _config_org(db, org, landing):
    db.add(OrganizationConfig(org_id=org.id, config={"config_version": "2.0", "customization": {"landing": landing}},
                              creation_date=NOW, update_date=NOW))
    await db.commit()


async def test_migration_keeps_inline_images_as_files(db, org, factory, upload):
    image = _data_url(PNG)
    await _config_org(db, org, _legacy(image))

    assert (await mig.run(dry_run=True, session_factory=factory)).counts() == {"converted": 1}
    assert upload.await_count == 0

    assert (await mig.run(session_factory=factory)).counts() == {"converted": 1}
    assert upload.await_count == 1
    filename = upload.await_args.args[4]
    home = (await db.execute(select(LandingPage).where(LandingPage.org_id == org.id).execution_options(populate_existing=True))).scalars().first()
    published = json.dumps(home.published)
    assert f"https://media.example.com/content/orgs/{org.org_uuid}/landing/{filename}" in published
    assert "data:image" not in published
    # The backup keeps the classic object exactly as it was.
    backup = (await db.execute(select(LandingLegacyBackup).where(LandingLegacyBackup.org_id == org.id))).scalars().first()
    assert backup.legacy == _legacy(image)


# ─── the deprecated classic PUT ───────────────────────────────────────────────


async def test_classic_import_keeps_inline_images_as_files(db, org, mock_request, admin_user, upload):
    await _config_org(db, org, {})
    detail = await service.import_legacy(mock_request, db, admin_user, org.id, copy.deepcopy(_legacy(_data_url(JPEG, "image/jpeg"))))
    published = json.dumps(detail["published_doc"])
    filename = upload.await_args.args[4]
    assert filename.endswith("_landing.jpg") and filename in published
    assert "data:image" not in published
