"""AI assignment generation service.

Generates a full assignment + graded tasks grounded on a course's content.
Structured output (``AIAssignmentPlan``) keeps the model on-rails; the service
then converts each task into the exact ``contents`` shape the server graders in
``src/services/courses/activities/assignments.py`` expect, stamping the ids
(questionUUID / optionUUID / blankUUID). Nothing is persisted here; the plan is
returned for the teacher to preview, edit, and save via the existing endpoints.
"""

from __future__ import annotations

import json
import logging
from uuid import uuid4

from sqlmodel.ext.asyncio.session import AsyncSession

from src.services.ai.base import get_chat_session_history, save_message_to_history
from src.services.ai.llm import generate, model_for_tier
from src.services.ai.rag.content_extraction import iter_course_content
from src.services.ai.schemas.assignment import (
    AIAssignmentPlan,
    AITask,
    GeneratedAssignmentPlan,
    GeneratedTask,
)
from src.services.courses.activities.quiz_modes import (
    GRADING_MODE_ALL_OR_NOTHING,
    RESPONSE_TYPE_MULTIPLE,
    count_correct_options,
)

logger = logging.getLogger(__name__)

MAX_TASKS = 10
MAX_CONTEXT_CHARS = 8000
# One lesson can fill at most this much of the context, so a long first
# lesson doesn't crowd out the rest of the course.
MAX_ACTIVITY_CONTEXT_CHARS = 2000

_SYSTEM_PROMPT = """You are an expert instructional designer generating a graded assignment for a course.

You know these task types and MUST use their exact structure:
- QUIZ: each question has options, each option marked correct or not, and a response_type:
    * response_type "single": exactly ONE option is correct; the learner picks one.
    * response_type "multiple": a select-all-that-apply question; mark EVERY correct
      option correct (two or more), and the learner must find all of them.
  At least one correct option per question, and response_type must match the number of
  correct options you mark. Use "multiple" when the material genuinely has several right
  answers; do not force it.
- FORM: fill-in-the-blank; each question has one or more blanks, each with the correct answer (and optional hint).
- SHORT_ANSWER: an open text prompt with a list of accepted answers and a match_mode (default case_insensitive).
- NUMBER_ANSWER: a prompt expecting a numeric answer, with correct_value and a tolerance (use 0 for exact).
- FILE_SUBMISSION: the student uploads a file; no auto-grading, so give clear instructions in the description.

Rules:
- Generate exactly the requested number of tasks, only of the allowed types.
- Populate ONLY the sub-object matching each task's assignment_type; leave the others null.
- Base tasks strictly on the provided course content; do not contradict it.
- Write in the same language as the course content / user's request.
- Every task needs a clear title, a student-facing description, and a helpful hint.
- Return ONLY the structured plan."""


async def _course_context(course_id: int, org_id: int, db_session: AsyncSession) -> str:
    """The course's text in reading order, up to ``MAX_CONTEXT_CHARS``.

    Lessons are extracted one at a time and extraction stops once the budget
    is full (it used to extract every lesson of the course, then keep the
    first 8000 characters, in id order). Translated copies of pages are left
    out: they repeat the same lesson in other languages.
    """
    parts: list[str] = []
    total = 0
    try:
        async for c in iter_course_content(course_id, org_id, db_session, translations=False):
            text = (c.get("text") or "").strip()
            if not text:
                continue
            header = f"# {c.get('chapter_name', '')} / {c.get('activity_name', '')}".strip()
            piece = f"{header}\n{text[:MAX_ACTIVITY_CONTEXT_CHARS]}"
            parts.append(piece)
            total += len(piece) + 2
            if total >= MAX_CONTEXT_CHARS:
                break
    except Exception:
        logger.warning("Failed to extract course content for assignment grounding", exc_info=True)
        if not parts:
            return ""
    return "\n\n".join(parts)[:MAX_CONTEXT_CHARS]


def _quiz_contents(task: AITask) -> dict:
    questions = []
    for q in (task.quiz.questions if task.quiz else []):
        options = [
            {
                "optionUUID": f"option_{uuid4()}",
                "text": opt.text,
                "fileID": "",
                "type": "text",
                "assigned_right_answer": bool(opt.is_correct),
            }
            for opt in q.options
        ]
        # The answer key wins over the declared mode. A model that marks two
        # options correct while labelling the question "single" would otherwise
        # produce a pick-one question the learner can never get right.
        response_type = q.response_type
        if count_correct_options(options) >= 2:
            response_type = RESPONSE_TYPE_MULTIPLE
        questions.append(
            {
                "questionUUID": f"question_{uuid4()}",
                "questionText": q.question_text,
                "response_type": response_type,
                "options": options,
            }
        )
    # Generated quizzes grade all-or-nothing, same as every hand-authored one;
    # the teacher can switch the task to partial credit in the task editor.
    return {"questions": questions, "grading_mode": GRADING_MODE_ALL_OR_NOTHING}


def _form_contents(task: AITask) -> dict:
    questions = []
    for q in (task.form.questions if task.form else []):
        blanks = []
        for b in q.blanks:
            blank = {
                "blankUUID": f"blank_{uuid4()}",
                "placeholder": b.placeholder,
                "correctAnswer": b.correct_answer,
            }
            if b.hint:
                blank["hint"] = b.hint
            blanks.append(blank)
        questions.append(
            {
                "questionUUID": f"question_{uuid4()}",
                "questionText": q.question_text,
                "blanks": blanks,
            }
        )
    return {"questions": questions}


def _short_answer_contents(task: AITask) -> dict:
    sa = task.short_answer
    if not sa:
        return {"prompt": "", "correct_answers": [], "match_mode": "case_insensitive"}
    contents = {
        "prompt": sa.prompt,
        "correct_answers": sa.correct_answers,
        "match_mode": sa.match_mode,
    }
    if sa.explanation:
        contents["explanation"] = sa.explanation
    return contents


def _number_answer_contents(task: AITask) -> dict:
    na = task.number_answer
    if not na:
        return {"prompt": "", "correct_value": 0, "tolerance": 0}
    contents = {
        "prompt": na.prompt,
        "correct_value": na.correct_value,
        "tolerance": na.tolerance,
    }
    if na.unit:
        contents["unit"] = na.unit
    if na.explanation:
        contents["explanation"] = na.explanation
    return contents


_CONTENTS_BUILDERS = {
    "QUIZ": _quiz_contents,
    "FORM": _form_contents,
    "SHORT_ANSWER": _short_answer_contents,
    "NUMBER_ANSWER": _number_answer_contents,
    "FILE_SUBMISSION": lambda _task: {},
}


def _to_generated_task(task: AITask) -> GeneratedTask:
    builder = _CONTENTS_BUILDERS.get(task.assignment_type, lambda _t: {})
    return GeneratedTask(
        title=task.title,
        description=task.description,
        hint=task.hint or "",
        assignment_type=task.assignment_type,
        contents=builder(task),
        max_grade_value=100,
    )


def _has_valid_answer_key(task: GeneratedTask) -> bool:
    """True when an auto-gradable task carries a usable answer key.

    The model occasionally emits a QUIZ question with no correct option, or an
    empty SHORT_ANSWER / FORM key. Persisting those produces a task that
    auto-grades every learner incorrectly (a no-correct quiz question scores a
    blank answer as full credit). Such tasks are dropped before the plan is
    returned. Non-auto-graded types (FILE_SUBMISSION, etc.) are always kept.
    """
    c = task.contents or {}
    t = task.assignment_type

    if t == "QUIZ":
        questions = c.get("questions") or []
        # At least one question must have at least one correct option, otherwise
        # nothing in the task can be meaningfully auto-scored.
        return any(
            any(bool(o.get("assigned_right_answer")) for o in (q.get("options") or []))
            for q in questions
            if isinstance(q, dict)
        )
    if t == "SHORT_ANSWER":
        return any((a or "").strip() for a in (c.get("correct_answers") or []))
    if t == "FORM":
        questions = c.get("questions") or []
        return any(
            any((b.get("correctAnswer") or "").strip() for b in (q.get("blanks") or []))
            for q in questions
            if isinstance(q, dict)
        )
    # NUMBER_ANSWER always has a numeric key; other types aren't auto-graded.
    return True


async def generate_assignment_plan(
    *,
    org_id: int,
    course_id: int,
    prompt: str,
    model_name: str,
    db_session: AsyncSession,
    num_tasks: int = 3,
    allowed_task_types: list[str] | None = None,
    session_uuid: str | None = None,
    user_id: int | None = None,
) -> tuple[GeneratedAssignmentPlan, str]:
    """Generate an assignment plan grounded on course content. Does not persist."""
    num_tasks = max(1, min(num_tasks, MAX_TASKS))
    allowed = allowed_task_types or ["QUIZ", "FORM", "SHORT_ANSWER", "NUMBER_ANSWER", "FILE_SUBMISSION"]

    context = await _course_context(course_id, org_id, db_session)
    # Hand the pooled connection back for the model call (nothing is pending;
    # the caller's session checks one out again to record the generation).
    await db_session.commit()

    session = get_chat_session_history(session_uuid)
    resolved_session_uuid = session["aichat_uuid"]
    history = session["message_history"]

    user_prompt = (
        f"Create an assignment with exactly {num_tasks} task(s).\n"
        f"Allowed task types: {', '.join(allowed)}.\n"
        f"Instructions: {prompt.strip()}\n\n"
        f"Course content:\n{context}"
    )

    plan: AIAssignmentPlan = await generate(
        model_name=model_name or model_for_tier("standard"),
        user_prompt=user_prompt,
        system_prompt=_SYSTEM_PROMPT,
        history=history,
        output_type=AIAssignmentPlan,
    )

    # Keep only allowed types and convert to grader-valid contents, then drop
    # any auto-gradable task the model left without a usable answer key so we
    # never persist a task that would mis-grade every learner.
    allowed_set = set(allowed)
    generated_tasks = []
    for t in plan.tasks:
        if t.assignment_type not in allowed_set:
            continue
        gen_task = _to_generated_task(t)
        if not _has_valid_answer_key(gen_task):
            logger.warning(
                "Dropping AI-generated %s task with no usable answer key",
                t.assignment_type,
            )
            continue
        generated_tasks.append(gen_task)

    # The prompt asks for exactly num_tasks, but a model can over-produce; cap
    # the persisted plan so a chatty response can't create more tasks than the
    # (already clamped) request allowed.
    generated_tasks = generated_tasks[:num_tasks]

    generated = GeneratedAssignmentPlan(
        title=plan.title,
        description=plan.description,
        grading_type=plan.grading_type,
        tasks=generated_tasks,
    )

    # Persist the actual generated plan (not just a count) so a refine turn can
    # amend it instead of regenerating from scratch.
    assistant_turn = json.dumps(generated.model_dump())
    try:
        save_message_to_history(
            resolved_session_uuid, prompt.strip(), assistant_turn,
            user_id=user_id, org_id=org_id, listed=False,
        )
    except Exception:
        logger.debug("Failed to persist assignment refine history", exc_info=True)

    return generated, resolved_session_uuid
