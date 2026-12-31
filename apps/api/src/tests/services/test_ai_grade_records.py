"""What the assignment service does with AI grades: hand-ins are passed on, the
rubric stays with graders, stored grades stay marked as AI."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from src.db.courses.assignment_ai_grades import AssignmentAIGrade
from src.db.courses.assignments import AIGradingModeEnum, AssignmentUserSubmissionStatus
from src.services.courses.activities import ai_grades, assignments

NOW = "2026-01-01T00:00:00+00:00"


def _ai_grade(assignment, user, status, attempt=1):
    return AssignmentAIGrade(
        assignment_id=assignment.id, user_id=user.id, org_id=assignment.org_id, course_id=assignment.course_id,
        assignment_ai_grade_uuid=f"grade_{uuid4()}", status=status, attempt_number=attempt, creation_date=NOW, update_date=NOW,
    )


async def test_a_hand_in_is_passed_on_when_grading_is_automatic(
    db, mock_request, regular_user, assignment, assignment_task, task_submission, monkeypatch
):
    assignment.ai_grading_mode = AIGradingModeEnum.AUTO
    assignment.ungraded = False
    db.add(assignment)
    await db.commit()
    grader = SimpleNamespace(schedule_auto_ai_grading=MagicMock())
    monkeypatch.setattr(assignments, "authorization_verify_based_on_roles", AsyncMock(return_value=False))
    monkeypatch.setattr(assignments, "check_trail_presence", AsyncMock(return_value=MagicMock(id=1)))
    with patch.object(assignments, "get_ee_module", return_value=grader):
        await assignments.create_assignment_submission(mock_request, "assignment_test", regular_user, db)
    grader.schedule_auto_ai_grading.assert_called_once_with(assignment.id, regular_user.id)


async def test_the_rubric_is_for_graders(db, mock_request, regular_user, admin_user, assignment, monkeypatch):
    assignment.ai_grading_instructions = "secret rubric"
    assignment.ai_grading_task_instructions = {"assignmenttask_test": "secret"}
    db.add(assignment)
    await db.commit()
    monkeypatch.setattr(assignments, "verify_activity_reader_access", AsyncMock())
    monkeypatch.setattr(assignments, "_is_assignment_instructor", AsyncMock(return_value=False))
    learner = await assignments.read_assignment(mock_request, "assignment_test", regular_user, db)
    assert learner.ai_grading_instructions is None and learner.ai_grading_task_instructions is None
    monkeypatch.setattr(assignments, "_is_assignment_instructor", AsyncMock(return_value=True))
    teacher = await assignments.read_assignment(mock_request, "assignment_test", admin_user, db)
    assert teacher.ai_grading_instructions == "secret rubric"


async def test_a_stored_ai_grade_stays_marked_as_one(
    db, mock_request, admin_user, regular_user, assignment, user_submission, monkeypatch
):
    db.add(_ai_grade(assignment, regular_user, "APPLIED"))
    await db.commit()
    monkeypatch.setattr(assignments, "authorize_assignment_access", AsyncMock(), raising=False)
    monkeypatch.setattr(assignments, "_is_assignment_instructor", AsyncMock(return_value=True))
    rows = await assignments.read_assignment_submissions(mock_request, "assignment_test", admin_user, db)
    assert rows[0]["ai_grade_status"] == "APPLIED"
    assert await ai_grades.applied_ai_grade(db, assignment.id, regular_user.id, user_submission) is None  # not graded yet
    user_submission.submission_status = AssignmentUserSubmissionStatus.GRADED
    assert (await ai_grades.applied_ai_grade(db, assignment.id, regular_user.id, user_submission)).status == "APPLIED"
    user_submission.attempt_number = 2
    assert await ai_grades.applied_ai_grade(db, assignment.id, regular_user.id, user_submission) is None  # an older attempt


async def test_learners_read_tasks_without_their_answers(
    db, mock_request, regular_user, assignment, assignment_task, monkeypatch
):
    monkeypatch.setattr(assignments, "verify_activity_reader_access", AsyncMock())
    monkeypatch.setattr(assignments, "_is_assignment_instructor", AsyncMock(return_value=False))
    with patch.object(assignments, "_strip_answer_key", return_value={"safe": True}) as strip:
        tasks = await assignments.read_assignment_tasks(mock_request, "assignment_test", regular_user, db)
    assert [t.contents for t in tasks] == [{"safe": True}]
    strip.assert_called_once()
