"""AI quiz generation service (in-editor `blockQuiz`).

Uses the provider-agnostic ``generate`` with a strict ``GeneratedQuiz`` output
type so the model result is always schema-valid, then stamps the ids the editor
expects. Multi-turn refinement is supported via the Redis chat session store
(the hybrid model's ephemeral half); durable kept quizzes are recorded via
``record_generation``.
"""

from __future__ import annotations

import json
import logging
from uuid import uuid4

from src.services.ai.base import get_chat_session_history, save_message_to_history
from src.services.ai.llm import generate, model_for_tier
from src.services.ai.rag.content_extraction import extract_text_from_prosemirror
from src.services.ai.schemas.quiz import GeneratedQuiz

logger = logging.getLogger(__name__)

MAX_QUESTIONS = 20
MAX_CONTEXT_CHARS = 6000

_SYSTEM_PROMPT = """You are an expert instructional designer creating quiz questions for a course.

Rules:
- Produce clear, unambiguous multiple-choice questions at the requested difficulty.
- Each question has 3-5 answer options; mark exactly the correct one(s) correct.
  At least one option MUST be correct.
- Set response_type per question:
    * "single": exactly one answer is correct, the learner picks one.
    * "multiple": a select-all-that-apply question; mark EVERY correct answer
      correct (two or more) and the learner must find all of them.
  response_type MUST match the number of answers you marked correct. Use
  "multiple" only when the content genuinely has several right answers.
- Write in the same language as the user's request/content.
- Base questions strictly on the provided course content when it is supplied;
  do not invent facts that contradict it.
- Return ONLY the structured quiz, no commentary."""


def _build_prompt(prompt: str, num_questions: int, difficulty: str | None, context: str) -> str:
    parts = [f"Create {num_questions} quiz question(s)."]
    if difficulty:
        parts.append(f"Difficulty: {difficulty}.")
    parts.append(f"Topic / instructions: {prompt.strip()}")
    if context:
        parts.append(f"\nCourse content to base the quiz on:\n{context[:MAX_CONTEXT_CHARS]}")
    return "\n".join(parts)


def _norm(text: str) -> str:
    return " ".join((text or "").split()).casefold()


def _to_block_quiz(generated: GeneratedQuiz, limit: int = MAX_QUESTIONS) -> dict:
    """Stamp the ids the editor `blockQuiz` node expects.

    Questions a learner could not answer are dropped: empty text, fewer than
    two distinct options, or no option marked correct (the player would mark
    every attempt wrong). Repeated questions and repeated options are dropped
    too, and the quiz keeps at most ``limit`` questions (the requested count).
    """
    questions = []
    seen: set[str] = set()
    for q in generated.questions:
        key = _norm(q.question)
        if not key or key in seen:
            continue
        answers = []
        seen_answers: set[str] = set()
        for a in q.answers:
            answer_key = _norm(a.answer)
            if not answer_key or answer_key in seen_answers:
                continue
            seen_answers.add(answer_key)
            answers.append(
                {
                    "answer_id": f"answer_{uuid4()}",
                    "answer": a.answer.strip(),
                    "correct": bool(a.correct),
                }
            )
        if len(answers) < 2 or not any(a["correct"] for a in answers):
            logger.warning("Dropping an AI quiz question with no usable answer key")
            continue
        seen.add(key)
        # The answer key wins over the declared mode: two correct answers make
        # the question a select-all-that-apply no matter what the model called
        # it, and a "single" label there would render radio semantics the
        # learner cannot satisfy.
        response_type = q.response_type
        if sum(1 for a in answers if a["correct"]) >= 2:
            response_type = "multiple"
        questions.append(
            {
                "question_id": f"question_{uuid4()}",
                "question": q.question.strip(),
                "type": q.type,
                "response_type": response_type,
                "answers": answers,
            }
        )
        if len(questions) >= limit:
            break
    return {"quizId": f"quiz_{uuid4()}", "questions": questions}


async def generate_quiz(
    *,
    org_id: int,
    prompt: str,
    model_name: str,
    activity_content: dict | None = None,
    num_questions: int = 5,
    difficulty: str | None = None,
    session_uuid: str | None = None,
    user_id: int | None = None,
) -> tuple[dict, str]:
    """Generate a `blockQuiz` payload. Returns ``(block_quiz_attrs, session_uuid)``.

    ``user_id`` is recorded as the refine session's owner; the router checks
    ownership of a client-supplied ``session_uuid`` before calling this.
    """
    num_questions = max(1, min(num_questions, MAX_QUESTIONS))

    context = ""
    if activity_content:
        try:
            context = extract_text_from_prosemirror(activity_content) or ""
        except Exception:
            logger.warning("Failed to extract activity content for quiz grounding", exc_info=True)

    session = get_chat_session_history(session_uuid)
    resolved_session_uuid = session["aichat_uuid"]
    history = session["message_history"]

    user_prompt = _build_prompt(prompt, num_questions, difficulty, context)

    generated: GeneratedQuiz = await generate(
        model_name=model_name or model_for_tier("standard"),
        user_prompt=user_prompt,
        system_prompt=_SYSTEM_PROMPT,
        history=history,
        output_type=GeneratedQuiz,
    )

    block_quiz = _to_block_quiz(generated, limit=num_questions)

    # Record the exchange so a follow-up refine turn can amend the actual quiz
    # (persist the generated questions, not just a count), in the shape the
    # model writes: the stamped ids would only add tokens to every refine.
    assistant_turn = json.dumps(
        {
            "questions": [
                {
                    "question": q["question"],
                    "response_type": q["response_type"],
                    "answers": [{"answer": a["answer"], "correct": a["correct"]} for a in q["answers"]],
                }
                for q in block_quiz.get("questions", [])
            ]
        },
        ensure_ascii=False,
    )
    try:
        save_message_to_history(
            resolved_session_uuid, prompt.strip(), assistant_turn,
            user_id=user_id, org_id=org_id, listed=False,
        )
    except Exception:
        logger.debug("Failed to persist quiz refine history", exc_info=True)

    return block_quiz, resolved_session_uuid
