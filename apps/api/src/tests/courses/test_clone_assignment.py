"""A copied course keeps working assignments: the copy of an assignment
activity gets its own assignment and tasks, never the learners' work."""

from datetime import datetime
from unittest.mock import patch

from sqlmodel import select

from src.db.courses.activities import Activity, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.courses.assignments import (
    Assignment,
    AssignmentTask,
    AssignmentTaskTypeEnum,
    GradingTypeEnum,
)
from src.db.courses.chapters import Chapter


async def _assignment_activity(db, org, course, chapter):
    now = str(datetime.now())
    activity = Activity(
        name="Plan your first harvest", activity_type=ActivityTypeEnum.TYPE_ASSIGNMENT,
        activity_sub_type=ActivitySubTypeEnum.SUBTYPE_ASSIGNMENT_ANY, content={}, published=True,
        org_id=org.id, course_id=course.id, activity_uuid="activity_orig", creation_date=now, update_date=now,
    )
    db.add(activity)
    await db.flush()
    assignment = Assignment(
        title="Plan", description="Write a plan", grading_type=GradingTypeEnum.NUMERIC, published=True,
        auto_grading=True, ai_grading_instructions="Full marks for a dated plan.",
        ai_grading_task_instructions={"assignmenttask_orig": "Check the dates."},
        org_id=org.id, course_id=course.id, chapter_id=chapter.id, activity_id=activity.id,
        assignment_uuid="assignment_orig", creation_date=now, update_date=now,
    )
    db.add(assignment)
    await db.flush()
    db.add(AssignmentTask(
        title="Your plan", description="", hint="", assignment_type=AssignmentTaskTypeEnum.FORM,
        contents={"questions": [1]}, max_grade_value=100, assignment_task_uuid="assignmenttask_orig", order=1,
        assignment_id=assignment.id, org_id=org.id, course_id=course.id, chapter_id=chapter.id,
        activity_id=activity.id, creation_date=now, update_date=now,
    ))
    await db.commit()
    return activity


async def test_a_copied_assignment_activity_has_its_own_assignment_and_tasks(db, org, course):
    from src.services.courses.courses import clone_activity

    now = str(datetime.now())
    chapter = Chapter(
        name="Harvest", description="", org_id=org.id, course_id=course.id,
        chapter_uuid="chapter_clone", creation_date=now, update_date=now,
    )
    db.add(chapter)
    await db.commit()
    original = await _assignment_activity(db, org, course, chapter)

    moved = []
    with patch("src.services.courses.transfer.storage_utils.list_directory", return_value=[]), \
         patch("src.services.courses.courses._copy_storage_directory", side_effect=lambda a, b: moved.append((a, b))), \
         patch("src.services.courses.courses._delete_storage_directory"):
        new = await clone_activity(
            db, original, [], org_uuid=org.org_uuid, org_id=org.id, source_course_path="x",
            new_course_uuid=course.course_uuid, new_course_path="y", new_course_id=course.id,
            new_chapter_id=chapter.id, order=2,
        )
    await db.commit()

    copy = (await db.execute(select(Assignment).where(Assignment.activity_id == new.id))).scalars().one()
    assert copy.assignment_uuid != "assignment_orig" and copy.ai_grading_instructions == "Full marks for a dated plan."
    tasks = (await db.execute(select(AssignmentTask).where(AssignmentTask.assignment_id == copy.id))).scalars().all()
    assert len(tasks) == 1 and tasks[0].assignment_task_uuid != "assignmenttask_orig"
    assert tasks[0].contents == {"questions": [1]} and tasks[0].activity_id == new.id
    assert copy.ai_grading_task_instructions == {tasks[0].assignment_task_uuid: "Check the dates."}
    # The task's files go under the copy's own ids.
    assert any(b.endswith(f"assignments/{copy.assignment_uuid}/tasks/{tasks[0].assignment_task_uuid}") for _a, b in moved)
    # The original is untouched.
    assert (await db.execute(select(Assignment).where(Assignment.activity_id == original.id))).scalars().one().assignment_uuid == "assignment_orig"
