"""Lessons taken out of their course are tidied up in time, with their course
and with their learners' accounts (courses/activities/removed.py)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlmodel import select

from src.db.courses.activities import Activity
from src.db.courses.activity_versions import ActivityVersion
from src.services.courses.activities import removed

@pytest.fixture(autouse=True)
def storage():
    with patch("src.services.courses.transfer.storage_utils.delete_storage_directory") as gone:
        yield gone


async def _out(db, uuid, course, days=40, **kept):
    """A lesson that left the course ``days`` ago."""
    row = (await db.execute(select(Activity).where(Activity.activity_uuid == uuid))).scalars().one()
    at = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    row.course_id = None
    row.extra_metadata = {removed.META: {"at": at, "course_id": course.id, "course_uuid": course.course_uuid, **kept}}
    db.add(row)
    await db.commit()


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


async def test_only_old_lessons_nothing_else_shows_are_deleted(db, org, course, chapter, activity, storage):
    await _out(db, "activity_test", course, days=5)
    assert await removed.purge_removed(org.id, db) == 0  # not old enough

    await _out(db, "activity_test", course)
    page = Activity(
        name="Page", activity_type=activity.activity_type, activity_sub_type=activity.activity_sub_type,
        activity_uuid="activity_page", org_id=org.id, course_id=course.id,
        content={"type": "doc", "content": [{"attrs": {"src": "activities/activity_test/images/a.png"}}]},
        creation_date="now", update_date="now",
    )
    db.add(page)
    await db.commit()
    assert await removed.purge_removed(org.id, db) == 0  # another page shows its picture

    page.content = {}
    db.add(page)
    await db.commit()
    assert await removed.purge_removed(org.id, db) == 1
    storage.assert_called_once_with(f"content/orgs/{org.org_uuid}/courses/{course.course_uuid}/activities/activity_test")
    assert (await db.execute(select(ActivityVersion))).scalars().all() == []


async def test_a_failure_while_tidying_changes_nothing(db, org, course, chapter, activity, storage):
    await _out(db, "activity_test", course)
    with patch.object(removed, "_shows_elsewhere", side_effect=RuntimeError("no")):
        assert await removed.purge_removed(org.id, db) == 0
    assert (await db.execute(select(Activity.activity_uuid))).scalars().all() == ["activity_test"]


async def test_deleting_a_course_takes_its_removed_lessons_along(db, org, course, chapter, activity):
    await removed.forget_course(course, db)
    await _out(db, "activity_test", course, days=1)
    await removed.forget_course(course, db)
    await db.commit()
    assert (await db.execute(select(Activity))).scalars().all() == []


async def test_deleting_an_account_drops_its_kept_progress(db, org, course, chapter, activity):
    await _out(db, "activity_test", course, days=1, by=7, steps=[{"user_id": 7}, {"user_id": 8}])
    await removed.forget_user(99, db)
    await removed.forget_user(8, db)
    await db.commit()
    kept = (await db.execute(select(Activity))).scalars().one().extra_metadata[removed.META]
    assert (kept["by"], kept["steps"]) == (7, [{"user_id": 7}])
    await removed.forget_user(7, db)
    await db.commit()
    kept = (await db.execute(select(Activity).execution_options(populate_existing=True))).scalars().one().extra_metadata[removed.META]
    assert (kept["by"], kept["steps"]) == (None, [])
