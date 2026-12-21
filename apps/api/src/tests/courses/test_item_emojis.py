"""The emoji of chapters and activities (``extra_metadata["emoji"]``): what
counts as one, the default, and that saving, reading and copying keep it."""

from unittest.mock import AsyncMock, patch

import pytest
from pydantic import BaseModel, ValidationError
from sqlmodel import select

from src.db.courses.activities import Activity, ActivityUpdate
from src.db.courses.chapters import Chapter
from src.services.courses.activities.activities import update_activity
from src.services.courses.chapters import get_course_chapters
from src.services.courses.courses import clone_course
from src.services.courses.emojis import (
    EmojiChange,
    NewEmoji,
    clean_emoji,
    default_emoji,
    emoji_of,
    emoji_patch,
    new_item_emoji,
)
from src.services.courses.transfer.export_service import _load_course_export_data


class _Params(BaseModel):
    new: NewEmoji = None
    change: EmojiChange = None


@pytest.mark.parametrize("value", ["🐋", " 🪸 ", "👩‍🏫", "👍🏽", "🇫🇷", "1️⃣", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "🛡️"])
def test_one_emoji_is_accepted(value):
    assert clean_emoji(value) == value.strip()


@pytest.mark.parametrize("value", ["", "  ", "a", "🐋🐟", "🐋 whale", "7", ":)", "<b>", None, 3, "👩‍👩‍👧‍👦" * 2])
def test_anything_else_is_not(value):
    assert clean_emoji(value) is None


def test_text_style_symbols_get_the_emoji_form():
    assert clean_emoji("⚙") == "⚙️"


def test_parameters():
    p = _Params(new="🐋", change="")
    assert (p.new, p.change) == ("🐋", "")
    assert _Params(new=" ").new is None and _Params().change is None
    for bad in ({"new": "whale"}, {"change": "🐋🐟"}, {"new": "x" * 17}):
        with pytest.raises(ValidationError):
            _Params(**bad)


def test_reading_ignores_odd_data():
    assert emoji_of({"emoji": " 🐋 "}) == "🐋"
    for bad in (None, [], {}, {"emoji": 3}, {"emoji": " "}, {"emoji": "x" * 17}):
        assert emoji_of(bad) is None
    assert emoji_patch("") == {"emoji": None} and emoji_patch("🐋") == {"emoji": "🐋"}


@pytest.mark.parametrize("name, kind, expected", [
    ("Ocean currents", "page", "🌊"),
    ("How networks talk", "page", "🌐"),
    ("Strong passwords", "page", "🔐"),
    ("Algebra quiz", "quiz", "🧮"),
    ("Welcome!", "page", "👋"),
    ("Recap", "page", "🔁"),
    ("Zxqv", "video", "🎬"),
    ("Zxqv", "quiz", "❓"),
    ("Zxqv", "assignment", "📝"),
    ("Zxqv", "practice", "🎯"),
    ("Zxqv", "chapter", "🗂️"),
])
def test_defaults_follow_the_name_then_the_kind(name, kind, expected):
    assert default_emoji(name, kind) == expected


def test_a_default_is_never_empty_and_never_changes():
    for name in ("", "Zxqv", "مقدمة", "第一课", "Déjà vu"):
        first = default_emoji(name)
        assert clean_emoji(first) == first and default_emoji(name) == first
    assert new_item_emoji("🦑", "Ocean") == "🦑"
    assert new_item_emoji(None, "Ocean") == new_item_emoji("squid", "Ocean") == "🌊"


async def _update(request, user, db, activity, metadata):
    with patch("src.services.courses.activities.activities.check_resource_access", new_callable=AsyncMock):
        return await update_activity(
            request, ActivityUpdate(extra_metadata=metadata), activity.activity_uuid, user, db
        )


async def test_activity_update_merges_metadata(db, org, course, chapter, activity, admin_user, mock_request):
    activity.extra_metadata = {"minutes": 5, "captions": [{"lang": "en"}]}
    db.add(activity)
    await db.commit()

    out = await _update(mock_request, admin_user, db, activity, {"emoji": "🐋"})
    assert out.extra_metadata == {"minutes": 5, "captions": [{"lang": "en"}], "emoji": "🐋"}
    # null takes one key away; what the server manages stays.
    out = await _update(mock_request, admin_user, db, activity, {"emoji": None, "captions": None})
    assert out.extra_metadata == {"minutes": 5, "captions": [{"lang": "en"}]}

    row = (await db.execute(select(Activity).where(Activity.id == activity.id))).scalars().one()
    await db.refresh(row)
    assert row.extra_metadata == out.extra_metadata


@pytest.mark.parametrize("slim", [True, False])
async def test_course_structure_carries_emojis(
    slim, db, org, course, chapter, activity, admin_user, mock_request, bypass_rbac
):
    chapter.extra_metadata = {"emoji": "🗺️"}
    activity.extra_metadata = {"emoji": "🐋", "hls": {"status": "ready"}}
    db.add_all([chapter, activity])
    await db.commit()
    [ch] = await get_course_chapters(
        mock_request, course.id, db, admin_user, with_unpublished_activities=True, slim=slim, course=course
    )
    assert ch.extra_metadata["emoji"] == "🗺️"
    assert ch.activities[0].extra_metadata["emoji"] == "🐋"


async def test_duplicating_and_exporting_a_course_keep_emojis(
    db, org, course, chapter, activity, admin_user, mock_request
):
    chapter.extra_metadata = {"emoji": "🗺️"}
    activity.extra_metadata = {"emoji": "🐋"}
    db.add_all([chapter, activity])
    await db.commit()

    _course, chapters = await _load_course_export_data(course, db)
    chapter_dict, activities = chapters[0]
    assert chapter_dict["extra_metadata"] == {"emoji": "🗺️"}
    assert activities[0][0]["extra_metadata"] == {"emoji": "🐋"}

    module = "src.services.courses.courses"
    with patch(f"{module}.check_resource_access", new_callable=AsyncMock), \
            patch(f"{module}.require_org_create_permission", new_callable=AsyncMock), \
            patch(f"{module}.check_limits_with_usage", new_callable=AsyncMock), \
            patch(f"{module}.increase_feature_usage", new_callable=AsyncMock), \
            patch(f"{module}._copy_storage_directory"):
        await clone_course(mock_request, course.course_uuid, admin_user, db)
    copies = (await db.execute(select(Chapter).where(Chapter.id != chapter.id))).scalars().all()
    assert [emoji_of(c.extra_metadata) for c in copies] == ["🗺️"]
    pages = (await db.execute(select(Activity).where(Activity.id != activity.id))).scalars().all()
    assert [emoji_of(a.extra_metadata) for a in pages] == ["🐋"]
