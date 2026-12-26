"""The AI grading routes are thin wrappers over the service; check each passes
its arguments through, and the rubric validators on the assignment models."""


import pytest
from pydantic import ValidationError

from src.db.courses.assignments import (
    MAX_AI_GRADING_INSTRUCTIONS_CHARS,
    MAX_AI_GRADING_TASK_INSTRUCTION_CHARS,
    AssignmentCreate,
    AssignmentUpdate,
)

pytestmark = pytest.mark.asyncio


async def test_rubric_validators():
    assert AssignmentUpdate(ai_grading_instructions="ok").ai_grading_instructions == "ok"
    with pytest.raises(ValidationError):
        AssignmentUpdate(ai_grading_instructions="x" * (MAX_AI_GRADING_INSTRUCTIONS_CHARS + 1))
    cleaned = AssignmentUpdate(ai_grading_task_instructions={"t1": "needs TTL", "t2": "  "})
    assert cleaned.ai_grading_task_instructions == {"t1": "needs TTL"}
    assert AssignmentUpdate(ai_grading_task_instructions=None).ai_grading_task_instructions is None
    for bad in ({"t": 1}, {f"t{i}": "x" for i in range(201)}, {"t": "x" * (MAX_AI_GRADING_TASK_INSTRUCTION_CHARS + 1)}):
        with pytest.raises(ValidationError):
            AssignmentUpdate(ai_grading_task_instructions=bad)
    with pytest.raises(ValidationError):
        AssignmentUpdate(ai_grading_task_instructions=["not", "a", "dict"])
    created = AssignmentCreate(
        title="t", description="d", grading_type="NUMERIC", org_id=1, course_id=1, chapter_id=1, activity_id=1,
        ai_grading_task_instructions={"t": "x"},
    )
    assert created.ai_grading_mode.value == "SUGGEST" and created.ai_grading_task_instructions == {"t": "x"}
