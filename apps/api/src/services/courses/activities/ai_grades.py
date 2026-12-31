"""Reads the record behind a grade that came from AI, so teachers and learners
always see it marked as such."""

from typing import Optional

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.courses.assignment_ai_grades import AIGradeStatusEnum, AssignmentAIGrade
from src.db.courses.assignments import AssignmentUserSubmission, AssignmentUserSubmissionStatus


async def ai_grade_row(db: AsyncSession, assignment_id: int, user_id: int) -> Optional[AssignmentAIGrade]:
    return (
        await db.execute(
            select(AssignmentAIGrade).where(
                AssignmentAIGrade.assignment_id == assignment_id,
                AssignmentAIGrade.user_id == user_id,
            )
        )
    ).scalars().first()


async def applied_ai_grade(
    db: AsyncSession, assignment_id: int, user_id: int, user_sub: AssignmentUserSubmission
) -> Optional[AssignmentAIGrade]:
    """The applied AI grade behind the learner's current, graded attempt."""
    if user_sub.submission_status != AssignmentUserSubmissionStatus.GRADED:
        return None
    row = await ai_grade_row(db, assignment_id, user_id)
    if (
        row is None
        or row.status != AIGradeStatusEnum.APPLIED.value
        or int(row.attempt_number or 1) != int(user_sub.attempt_number or 1)
    ):
        return None
    return row
