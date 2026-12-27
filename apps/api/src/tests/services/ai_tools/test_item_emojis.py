"""Emojis of chapters and lessons through the assistant's course tools."""

# Fixtures imported from the other tool tests are used as test arguments.
# ruff: noqa: F811

from __future__ import annotations

import pytest
from sqlmodel import select

from src.db.courses.activities import Activity
from src.db.courses.chapters import Chapter
from src.services.ai.tools import course_build as cb
from src.services.courses.emojis import emoji_of
from src.tests.services.ai_tools.test_course_build import (  # noqa: F401
    build,
    page,
    quiet_assignments,
    quiet_services,
    redis_store,
)
from src.tests.services.ai_tools.test_structure import (  # noqa: F401
    _ctx,
    call,
    chapter_two,
    denied,
    environment,
    fake_redis,
    ok,
    registry,
)

COURSE = {"course_uuid": "course_test"}


async def _emojis(db) -> dict[str, str | None]:
    out = {}
    for model, key in ((Chapter, "chapter_uuid"), (Activity, "activity_uuid")):
        for row in (await db.execute(select(model).execution_options(populate_existing=True))).scalars().all():
            out[row.name] = emoji_of(row.extra_metadata)
    return out


async def test_new_items_get_the_emoji_given_or_a_default(registry, db, org, admin_user, course):
    ctx = _ctx(db, org, admin_user)
    made = ok(await call(registry, "create_chapter", {**COURSE, "name": "Ocean life", "emoji": "🐙"}, ctx))
    assert made["chapter"]["emoji"] == "🐙"
    uuid = made["chapter"]["uuid"]
    plain = ok(await call(registry, "create_chapter", {**COURSE, "name": "Recap"}, ctx))
    assert plain["chapter"]["emoji"] == "🔁"
    one = ok(await call(registry, "create_activity", {"chapter_uuid": uuid, "name": "Whales", "markdown": "Big."}, ctx))
    assert one["activity"]["emoji"] == "🐋"
    many = ok(await call(registry, "create_activities", {"chapter_uuid": uuid, "pages": [
        {"name": "Squid", "emoji": "🦑", "markdown": "x"}, {"name": "Reefs", "markdown": "x"}]}, ctx))
    assert [a["emoji"] for a in many["activities"]] == ["🦑", "🪸"]
    assert await _emojis(db) == {
        "Ocean life": "🐙", "Recap": "🔁", "Whales": "🐋", "Squid": "🦑", "Reefs": "🪸"}

    bad = await call(registry, "create_chapter", {**COURSE, "name": "X", "emoji": "octopus"}, ctx)
    assert "exactly one emoji" in denied(bad, "invalid_args")


async def test_a_new_course_outline_gets_emojis(registry, db, org, admin_user):
    ok(await call(registry, "create_course", {"name": "Sea", "chapters": [
        {"name": "Ocean", "activities": [{"name": "Coral", "emoji": "🐠"}, {"name": "Tides"}]}]}, _ctx(db, org, admin_user)))
    assert await _emojis(db) == {"Ocean": "🌊", "Coral": "🐠", "Tides": "🌊"}


@pytest.mark.parametrize("kind", ["chapter", "activity"])
async def test_update_sets_removes_and_undoes(kind, registry, db, org, admin_user, course, chapter, activity):
    ctx = _ctx(db, org, admin_user)
    row = chapter if kind == "chapter" else activity
    row.extra_metadata = {"note": 1}
    db.add(row)
    await db.commit()
    name, key = row.name, f"{kind}_uuid"
    ids = {key: getattr(row, key)}

    out = ok(await call(registry, f"update_{kind}", {**ids, "emoji": "🐋"}, ctx))
    assert out["undo"]["args"] == {**ids, "emoji": ""}
    await db.refresh(row)
    assert row.extra_metadata == {"note": 1, "emoji": "🐋"}
    # A rename leaves the emoji alone.
    ok(await call(registry, f"update_{kind}", {**ids, "name": name + "!"}, ctx))
    assert (await _emojis(db))[name + "!"] == "🐋"
    ok(await call(registry, out["undo"]["tool"], out["undo"]["args"], ctx))
    assert (await _emojis(db))[name + "!"] is None


async def test_get_course_shows_emojis(registry, db, org, admin_user, course, chapter, activity):
    chapter.extra_metadata = {"emoji": "🗺️"}
    db.add(chapter)
    await db.commit()
    out = ok(await call(registry, "get_course", COURSE, _ctx(db, org, admin_user)))
    assert out["chapters"][0]["emoji"] == "🗺️"
    assert "emoji" not in out["chapters"][0]["activities"][0]


async def test_set_course_emojis_and_undo(registry, db, org, admin_user, course, chapter, activity, chapter_two):
    ctx = _ctx(db, org, admin_user)
    activity.extra_metadata = {"emoji": "📖", "note": 1}
    db.add(activity)
    await db.commit()
    before = await _emojis(db)
    out = ok(await call(registry, "set_course_emojis", {**COURSE, "items": [
        {"uuid": chapter.chapter_uuid, "emoji": "🗺️"},
        {"uuid": activity.activity_uuid, "emoji": "🐋"},
        {"uuid": "activity_three", "emoji": ""},
    ]}, ctx))
    assert {i["uuid"]: i["emoji"] for i in out["items"]} == {chapter.chapter_uuid: "🗺️", activity.activity_uuid: "🐋"}
    assert out["already"] == 1
    await db.refresh(activity)
    assert activity.extra_metadata == {"emoji": "🐋", "note": 1}

    assert out["undo"]["tool"] == "set_course_emojis"
    ok(await call(registry, out["undo"]["tool"], out["undo"]["args"], ctx))
    assert await _emojis(db) == before

    same = ok(await call(registry, "set_course_emojis", {**COURSE, "items": [
        {"uuid": activity.activity_uuid, "emoji": "📖"}]}, ctx))
    assert "undo" not in same and "Nothing to change" in same["summary"]


async def test_set_course_emojis_refusals(
    registry, db, org, admin_user, regular_user, course, chapter, activity
):
    ctx = _ctx(db, org, admin_user)
    good = {"uuid": activity.activity_uuid, "emoji": "🐋"}
    # One id from elsewhere stops the call before anything is written.
    for uuid in ("activity_elsewhere", "chapter_elsewhere"):
        denied(await call(registry, "set_course_emojis", {**COURSE, "items": [good, {"uuid": uuid, "emoji": "🐟"}]}, ctx))
    denied(await call(registry, "set_course_emojis", {**COURSE, "items": []}, ctx), "invalid_args")
    denied(await call(registry, "set_course_emojis", {**COURSE, "items": [{**good, "emoji": "fish"}]}, ctx), "invalid_args")
    denied(await call(registry, "set_course_emojis", {**COURSE, "items": [good]}, _ctx(db, org, regular_user, approved=True)))
    assert not any((await _emojis(db)).values())


# ─── build_course ────────────────────────────────────────────────────────────


async def test_build_course_sets_and_updates_emojis(db, org, admin_user):
    spec = {"course": {"name": "Sea"}, "chapters": [{"key": "c", "name": "Ocean", "emoji": "🐙", "activities": [
        page("Coral", "a", emoji="🐠", markdown="x"),
        page("Zxqv exam", "b", kind="assignment", tasks=[]),
        page("Watch", "v", kind="youtube", url="https://www.youtube.com/watch?v=aqz-KE-bpKQ"),
    ]}]}
    r = (await build(db, org, admin_user, spec)).result
    assert r["ok"] is True, r
    assert await _emojis(db) == {"Ocean": "🐙", "Coral": "🐠", "Zxqv exam": "❓", "Watch": "🎬"}

    update = {"course_uuid": r["course"]["uuid"], "chapters": [{"key": "c", "name": "Ocean", "activities": [
        page("Coral", "a", emoji="🪸", markdown="x"),
        page("Watch again", "v", kind="youtube", url="https://www.youtube.com/watch?v=aqz-KE-bpKQ"),
    ]}]}
    plan = (await build(db, org, admin_user, {**update, "dry_run": True})).result
    actions = {s["name"]: s["action"] for s in plan["steps"] if s.get("name")}
    # No emoji in the spec means: leave the one it has.
    assert actions == {"Ocean": "unchanged", "Coral": "update", "Watch again": "update"}
    assert (await build(db, org, admin_user, update)).result["ok"] is True
    # The renamed video is updated in place, not made twice.
    assert await _emojis(db) == {"Ocean": "🐙", "Coral": "🪸", "Zxqv exam": "❓", "Watch again": "🎬"}


def test_spec_digest_ignores_unset_emojis():
    spec = {"course": {"name": "Sea"}, "chapters": [{"name": "Ocean", "activities": [page("Coral", markdown="x")]}]}
    dump = cb._digest_dump(cb.BuildCourseParams.model_validate(spec))
    assert "emoji" not in str(dump)
    spec["chapters"][0]["emoji"] = "🐙"
    assert "🐙" in str(cb._digest_dump(cb.BuildCourseParams.model_validate(spec)))
