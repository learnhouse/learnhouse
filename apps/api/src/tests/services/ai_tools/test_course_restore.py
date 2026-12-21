"""Deleting a lesson so it can be put back, and putting lessons back
(course_restore.py, courses/activities/removed.py)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlmodel import select

from src.db.courses.activities import Activity, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.chapter_activities import ChapterActivity
from src.db.trail_runs import TrailRun
from src.db.trail_steps import TrailStep
from src.db.trails import Trail
from src.services.ai.tools import ToolRegistry, activities, content_edit, course_restore
from src.services.ai.tools.chapters import current_order
from src.services.courses.activities import removed
from src.tests.services.ai_tools.test_courses import _add_activity, call, ctx_for

NOW = str(datetime.now())


@pytest.fixture
def registry():
    r = ToolRegistry()
    r.register_all([*activities.SPECS, *course_restore.SPECS, *content_edit.SPECS])
    return r


@pytest.fixture(autouse=True)
def storage():
    with patch("src.services.courses.transfer.storage_utils.delete_storage_directory") as gone, \
            patch("src.services.courses.activities.removed.enqueue_course", new=AsyncMock()):
        yield gone


async def _learner(db, org, course, user, activity_id):
    trail = Trail(id=1, org_id=org.id, user_id=user.id, trail_uuid="trail_1", creation_date=NOW, update_date=NOW)
    db.add(trail)
    await db.commit()
    db.add(TrailRun(id=1, trail_id=1, course_id=course.id, org_id=org.id, user_id=user.id, creation_date=NOW, update_date=NOW))
    await db.commit()
    db.add(TrailStep(
        complete=True, teacher_verified=False, grade="A", data={}, trailrun_id=1, trail_id=1, activity_id=activity_id,
        course_id=course.id, org_id=org.id, user_id=user.id, creation_date=NOW, update_date=NOW,
    ))
    await db.commit()


async def _lessons(ctx, course) -> list[str]:
    """The course's lessons in order, as uuids."""
    order, _chapters, ids = await current_order(ctx, course)
    uuid_of = {v: k for k, v in ids.items()}
    return [uuid_of[a] for _cid, acts in order for a in acts]


async def test_a_deleted_lesson_goes_back_where_it_was(registry, db, org, admin_user, course, chapter, activity, storage):
    await _add_activity(db, org, course, chapter, id=2, uuid="activity_two", name="Two", order=2)
    await _add_activity(db, org, course, chapter, id=3, uuid="activity_three", name="Three", order=3)
    ctx = ctx_for(db, org, admin_user, approved=True)
    done = await call(registry, ctx, "delete_activity", {"activity_uuid": "activity_two"})
    assert done.status == "executed" and done.result["can_be_put_back_for_days"] == 30
    storage.assert_not_called()
    assert await _lessons(ctx, course) == ["activity_test", "activity_three"]
    again = await call(registry, ctx, "delete_activity", {"activity_uuid": "activity_two"})
    assert again.status == "denied" and again.denied_code == "http_404"

    back = await call(registry, ctx, done.result["undo"]["tool"], done.result["undo"]["args"])
    assert back.status == "executed", back.reason
    assert await _lessons(ctx, course) == ["activity_test", "activity_two", "activity_three"]
    row = (await db.execute(select(Activity).where(Activity.activity_uuid == "activity_two"))).scalars().one()
    assert row.course_id == course.id and removed.META not in (row.extra_metadata or {})


async def test_its_place_was_taken(registry, db, org, admin_user, course, chapter, activity):
    await _add_activity(db, org, course, chapter, id=2, uuid="activity_two", name="Two", order=2)
    ctx = ctx_for(db, org, admin_user, approved=True)
    await call(registry, ctx, "delete_activity", {"activity_uuid": "activity_test"})
    link = (await db.execute(select(ChapterActivity))).scalars().one()
    link.order = 1
    db.add(link)
    await db.commit()
    await call(registry, ctx, "restore_course_items", {"course_uuid": "course_test", "removed": ["activity_test"]})
    assert await _lessons(ctx, course) == ["activity_test", "activity_two"]


async def test_learners_progress_asks_a_person_and_comes_back(
    registry, db, org, admin_user, regular_user, course, chapter, activity
):
    await _learner(db, org, course, regular_user, activity.id)
    # A policy that lets the call run on its own is not a person's yes.
    from dataclasses import replace

    auto = replace(ctx_for(db, org, admin_user, approved=True), policy_approved=True)
    held = await call(registry, auto, "delete_activity", {"activity_uuid": "activity_test"})
    assert held.denied_code == "approval_required" and "already completed" in held.reason
    ctx = ctx_for(db, org, admin_user, approved=True)
    done = await call(registry, ctx, "delete_activity", {"activity_uuid": "activity_test"})
    assert done.status == "executed"
    assert (await db.execute(select(TrailStep))).scalars().all() == []
    await call(registry, ctx, "restore_course_items", done.result["undo"]["args"])
    step = (await db.execute(select(TrailStep))).scalars().one()
    assert (step.complete, step.grade, step.course_id) == (True, "A", course.id)


async def test_an_assignment_is_deleted_for_good(registry, db, org, admin_user, course, chapter, activity, storage):
    activity.activity_type = ActivityTypeEnum.TYPE_ASSIGNMENT
    activity.activity_sub_type = ActivitySubTypeEnum.SUBTYPE_ASSIGNMENT_ANY
    db.add(activity)
    await db.commit()
    done = await call(registry, ctx_for(db, org, admin_user, approved=True), "delete_activity", {"activity_uuid": "activity_test"})
    assert done.status == "executed" and "undo" not in done.result
    assert (await db.execute(select(Activity))).scalars().all() == []
    storage.assert_called_once()


async def test_pages_go_back_to_a_version(registry, db, org, admin_user, course, chapter, activity):
    ctx = ctx_for(db, org, admin_user, approved=True)
    for text in ("First words of the page.", "Other words entirely."):
        out = await call(registry, ctx, "write_activity_content", {"activity_uuid": "activity_test", "markdown": text})
        assert out.status == "executed", out.reason
    before = out.result["version_before"]
    back = await call(registry, ctx, "restore_course_items", {
        "course_uuid": "course_test", "pages": [{"activity_uuid": "activity_test", "version": before, "name": "Old name"}],
    })
    assert back.status == "executed", back.reason
    assert "failed" not in back.result
    await db.refresh(activity)
    assert "First words" in str(activity.content) and activity.name == "Old name"
    nothing = await call(registry, ctx, "restore_course_items", {"course_uuid": "course_test"})
    assert nothing.status == "denied"


async def test_purge_keeps_a_lesson_whose_pictures_are_used(db, org, admin_user, course, chapter, activity, storage):
    await _add_activity(db, org, course, chapter, id=2, uuid="activity_used", name="Used")
    await _add_activity(db, org, course, chapter, id=3, uuid="activity_gone", name="Gone")
    long_ago = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    for uuid in ("activity_used", "activity_gone"):
        row = (await db.execute(select(Activity).where(Activity.activity_uuid == uuid))).scalars().one()
        row.course_id = None
        row.extra_metadata = {removed.META: {"at": long_ago, "course_id": course.id, "course_uuid": "course_test"}}
        db.add(row)
    activity.content = {"type": "doc", "content": [
        {"type": "blockImage", "attrs": {"blockObject": {"content": {"activity_uuid": "activity_used"}}}},
    ]}
    db.add(activity)
    await db.commit()
    assert await removed.purge_removed(org.id, db) == 1
    left = {a.activity_uuid for a in (await db.execute(select(Activity))).scalars()}
    assert left == {"activity_test", "activity_used"}
    assert storage.call_args.args[0].endswith("activities/activity_gone")


async def test_what_cannot_be_removed_or_put_back(db, org, admin_user, course, chapter, activity):
    from fastapi import HTTPException

    from src.services.ai.tools.base import make_synthetic_request

    request = make_synthetic_request()
    assert await removed.learners_in(db, []) == {}
    assert await removed.course_removed_from(db, activity) is None  # still in its course
    with pytest.raises(HTTPException) as unknown:
        await removed.remove_activity(request, "activity_nope", admin_user, db)
    assert unknown.value.status_code == 404
    with pytest.raises(HTTPException) as never_removed:
        await removed.restore_activity(request, "activity_test", org.id, admin_user, db)
    assert never_removed.value.status_code == 404
    activity.activity_type = ActivityTypeEnum.TYPE_ASSIGNMENT
    db.add(activity)
    await db.commit()
    with pytest.raises(HTTPException) as assignment:
        await removed.remove_activity(request, "activity_test", admin_user, db)
    assert assignment.value.status_code == 400


async def test_a_removed_lesson_knows_its_course_and_needs_a_chapter(db, org, admin_user, course, chapter, activity):
    from fastapi import HTTPException
    from sqlalchemy import delete

    from src.db.courses.course_chapters import CourseChapter
    from src.services.ai.tools.base import make_synthetic_request

    request = make_synthetic_request()
    gone = await removed.remove_activity(request, "activity_test", admin_user, db)
    assert (await removed.course_removed_from(db, gone)).id == course.id
    await db.execute(delete(CourseChapter))
    await db.commit()
    with pytest.raises(HTTPException) as full:
        await removed.restore_activity(request, "activity_test", org.id, admin_user, db)
    assert full.value.status_code == 409


async def test_failures_while_tidying_change_nothing(db, org, admin_user, regular_user, course, chapter, activity):
    from src.services.ai.tools.base import make_synthetic_request

    request = make_synthetic_request()
    await _learner(db, org, course, regular_user, activity.id)
    gone = await removed.remove_activity(request, "activity_test", admin_user, db)
    steps = gone.extra_metadata[removed.META]["steps"]
    # The lesson is back even when a learner's tick cannot be written.
    org_id = org.id
    await removed.restore_activity(request, "activity_test", org_id, admin_user, db)
    with patch.object(db, "execute", new=AsyncMock(side_effect=RuntimeError("db"))):
        assert await removed.purge_removed(org_id, db) == 0
    for row in (activity, course):
        await db.refresh(row)
    # A tick the database refuses is left out, and only that.
    await removed.remove_activity(request, "activity_test", admin_user, db)
    await db.refresh(activity)
    kept = activity.extra_metadata[removed.META]
    activity.extra_metadata = {removed.META: {**kept, "steps": [{**steps[0], "complete": None}]}}
    db.add(activity)
    await db.commit()
    await removed.restore_activity(request, "activity_test", org_id, admin_user, db)
    assert (await db.execute(select(TrailStep))).scalars().all() == []
    assert (await db.execute(select(Activity).where(Activity.activity_uuid == "activity_test"))).scalars().one().course_id


async def test_the_lessons_that_can_come_back_newest_first(db, org, admin_user, course, chapter, activity):
    from src.services.ai.tools.base import make_synthetic_request

    await _add_activity(db, org, course, chapter, id=2, uuid="activity_two", name="Two", order=2)
    for uuid in ("activity_test", "activity_two"):
        await removed.remove_activity(make_synthetic_request(), uuid, admin_user, db)
    assert [a.activity_uuid for a in await removed.recently_removed(db, course)] == ["activity_two", "activity_test"]


async def test_what_a_removed_lesson_keeps_cannot_be_forged(db, org, admin_user, regular_user, course, chapter, activity):
    from src.db.courses.activities import ActivityUpdate
    from src.services.ai.tools.base import make_synthetic_request
    from src.services.courses.activities.activities import update_activity

    await _learner(db, org, course, regular_user, activity.id)
    forged = {"at": NOW, "course_uuid": "course_test", "steps": [{"user_id": admin_user.id, "trailrun_id": 1}]}
    await update_activity(make_synthetic_request(), ActivityUpdate(extra_metadata={removed.META: forged}), "activity_test", admin_user, db)
    await db.refresh(activity)
    assert removed.META not in (activity.extra_metadata or {})
    # A lesson that is in its course is not put back, whatever it says.
    activity.extra_metadata = {removed.META: forged}
    db.add(activity)
    await db.commit()
    with pytest.raises(HTTPException) as e:
        await removed.restore_activity(make_synthetic_request(), "activity_test", org.id, admin_user, db)
    assert e.value.status_code == 404
    # Progress comes back only into the learner's own run in this course.
    await removed._restore_steps(db, activity, course, forged["steps"] + [{"user_id": regular_user.id, "trailrun_id": 99}])
    assert len((await db.execute(select(TrailStep))).scalars().all()) == 1


async def test_taking_lessons_out_again_stays_in_the_course(
    registry, db, org, admin_user, regular_user, course, chapter, activity
):
    from dataclasses import replace

    ctx = ctx_for(db, org, admin_user, approved=True)
    out = await call(registry, ctx, "restore_course_items", {"course_uuid": "course_test", "added": ["activity_elsewhere"]})
    assert out.result["failed"][0]["reason"] == "This lesson is not in this course."
    await _learner(db, org, course, regular_user, activity.id)
    auto = replace(ctx, policy_approved=True)
    held = await call(registry, auto, "restore_course_items", {"course_uuid": "course_test", "added": ["activity_test"]})
    assert held.denied_code == "approval_required" and "already completed" in held.reason
    done = await call(registry, ctx, "restore_course_items", {"course_uuid": "course_test", "added": ["activity_test"]})
    assert done.status == "executed" and "failed" not in done.result


async def _out(db, uuid, course, days=40, **kept):
    """A lesson that left the course ``days`` ago."""
    row = (await db.execute(select(Activity).where(Activity.activity_uuid == uuid))).scalars().one()
    at = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    row.course_id = None
    row.extra_metadata = {removed.META: {"at": at, "course_id": course.id, "course_uuid": course.course_uuid, **kept}}
    db.add(row)
    await db.commit()


async def test_purge_keeps_files_a_version_can_bring_back(db, org, course, chapter, activity, storage):
    from src.db.courses.activity_versions import ActivityVersion

    await _add_activity(db, org, course, chapter, id=2, uuid="activity_two", name="Two", order=2)
    await _out(db, "activity_two", course)
    version = ActivityVersion(
        activity_id=activity.id, org_id=org.id, version_number=1,
        content={"type": "doc", "content": [{"type": "blockImage", "attrs": {"from": "activity_two"}}]},
    )
    db.add(version)
    await db.commit()
    assert await removed.purge_all_removed(db) == 0
    storage.assert_not_called()
    await db.delete(version)
    await db.commit()
    assert await removed.purge_all_removed(db) == 1
    storage.assert_called_once()


async def test_the_daily_tidy_up_reaches_organizations_that_remove_nothing_more(db, org, course, chapter, activity, storage):
    import src.core.events.database as database
    from src.services.backfill.jobs import run_all

    class Session:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *_exc):
            return False

    await _out(db, "activity_test", course)
    with patch.object(database, "_async_session_factory", Session):
        assert await run_all(["removed"]) == {"removed": {"deleted": 1}}
    assert (await db.execute(select(Activity))).scalars().all() == []


async def test_a_lesson_put_back_during_the_purge_stays(db, org, course, chapter, activity, storage):
    await _out(db, "activity_test", course)

    async def put_back(_db, row, _course_id):
        row.course_id = course.id
        db.add(row)
        await db.commit()
        return False

    with patch.object(removed, "_shows_elsewhere", new=put_back):
        assert await removed.purge_removed(org.id, db) == 0
    storage.assert_not_called()


async def test_deleting_a_course_takes_its_removed_lessons_along(db, org, course, chapter, activity):
    await _add_activity(db, org, course, chapter, id=2, uuid="activity_two", name="Two", order=2)
    await _out(db, "activity_test", course, days=1)
    await _out(db, "activity_two", course, days=1, course_uuid="course_other")
    await removed.forget_course(course, db)
    await db.commit()
    assert [a.activity_uuid for a in (await db.execute(select(Activity))).scalars()] == ["activity_two"]


async def test_deleting_an_account_drops_its_kept_progress(db, org, admin_user, regular_user, course, chapter, activity):
    await _add_activity(db, org, course, chapter, id=2, uuid="activity_two", name="Two", order=2)
    await _out(db, "activity_test", course, by=regular_user.id, steps=[{"user_id": regular_user.id}, {"user_id": admin_user.id}])
    await _out(db, "activity_two", course, by=admin_user.id, steps=[{"user_id": admin_user.id}])
    await removed.forget_user(regular_user.id, db)
    await db.commit()
    await db.refresh(activity)
    kept = activity.extra_metadata[removed.META]
    assert kept["steps"] == [{"user_id": admin_user.id}] and kept["by"] is None and kept["course_uuid"] == "course_test"
