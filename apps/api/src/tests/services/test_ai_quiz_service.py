"""Tests for src/services/ai/quiz.py (AI editor quiz generation)."""

from unittest.mock import AsyncMock, patch

import pytest

import src.services.ai.quiz as quizsvc
from src.services.ai.schemas.quiz import GeneratedQuiz, GenQuizAnswer, GenQuizQuestion

pytestmark = pytest.mark.asyncio


def _generated():
    return GeneratedQuiz(
        questions=[
            GenQuizQuestion(
                question="2+2?",
                type="multiple_choice",
                answers=[GenQuizAnswer(answer="3", correct=False), GenQuizAnswer(answer="4", correct=True)],
            )
        ]
    )


def test_to_block_quiz_stamps_ids():
    bq = quizsvc._to_block_quiz(_generated())
    assert bq["quizId"].startswith("quiz_")
    q = bq["questions"][0]
    assert q["question_id"].startswith("question_")
    assert q["answers"][1]["answer_id"].startswith("answer_")
    assert q["answers"][1]["correct"] is True
    assert q["response_type"] == "single"


def test_to_block_quiz_keeps_a_declared_select_all_that_apply_question():
    generated = GeneratedQuiz(questions=[GenQuizQuestion(
        question="Which are primes?", response_type="multiple",
        answers=[GenQuizAnswer(answer="2", correct=True),
                 GenQuizAnswer(answer="3", correct=True),
                 GenQuizAnswer(answer="4", correct=False)])])
    assert quizsvc._to_block_quiz(generated)["questions"][0]["response_type"] == "multiple"


def test_to_block_quiz_promotes_a_mislabelled_single_with_two_correct_answers():
    """Two correct answers make it select-all-that-apply whatever the model said."""
    generated = GeneratedQuiz(questions=[GenQuizQuestion(
        question="Which are primes?", response_type="single",
        answers=[GenQuizAnswer(answer="2", correct=True),
                 GenQuizAnswer(answer="3", correct=True)])])
    assert quizsvc._to_block_quiz(generated)["questions"][0]["response_type"] == "multiple"


def test_build_prompt_includes_difficulty_and_context():
    p = quizsvc._build_prompt("photosynthesis", 3, "hard", "leaf content")
    assert "3 quiz question" in p and "hard" in p and "leaf content" in p


async def test_generate_quiz_happy_path_with_grounding():
    with patch.object(quizsvc, "get_chat_session_history", return_value={"aichat_uuid": "s1", "message_history": []}), \
         patch.object(quizsvc, "extract_text_from_prosemirror", return_value="grounded text"), \
         patch.object(quizsvc, "generate", new=AsyncMock(return_value=_generated())), \
         patch.object(quizsvc, "save_message_to_history") as save:
        block_quiz, session_uuid = await quizsvc.generate_quiz(
            org_id=1,
            prompt="make a quiz",
            model_name="m",
            activity_content={"type": "doc"},
            num_questions=5,
        )
    assert session_uuid == "s1"
    assert len(block_quiz["questions"]) == 1
    save.assert_called_once()


async def test_generate_quiz_clamps_question_count():
    captured = {}

    async def fake_generate(**kwargs):
        captured["prompt"] = kwargs["user_prompt"]
        return _generated()

    with patch.object(quizsvc, "get_chat_session_history", return_value={"aichat_uuid": "s1", "message_history": []}), \
         patch.object(quizsvc, "generate", new=fake_generate), \
         patch.object(quizsvc, "save_message_to_history"):
        await quizsvc.generate_quiz(org_id=1, prompt="p", model_name="m", num_questions=999)
    assert f"{quizsvc.MAX_QUESTIONS} quiz question" in captured["prompt"]


async def test_generate_quiz_extraction_failure_is_tolerated():
    with patch.object(quizsvc, "get_chat_session_history", return_value={"aichat_uuid": "s1", "message_history": []}), \
         patch.object(quizsvc, "extract_text_from_prosemirror", side_effect=Exception("bad content")), \
         patch.object(quizsvc, "generate", new=AsyncMock(return_value=_generated())), \
         patch.object(quizsvc, "save_message_to_history"):
        block_quiz, _ = await quizsvc.generate_quiz(
            org_id=1, prompt="p", model_name="m", activity_content={"x": 1}
        )
    assert block_quiz["questions"]


async def test_generate_quiz_save_failure_is_swallowed():
    with patch.object(quizsvc, "get_chat_session_history", return_value={"aichat_uuid": "s1", "message_history": []}), \
         patch.object(quizsvc, "generate", new=AsyncMock(return_value=_generated())), \
         patch.object(quizsvc, "save_message_to_history", side_effect=Exception("redis down")):
        block_quiz, _ = await quizsvc.generate_quiz(org_id=1, prompt="p", model_name="m")
    assert block_quiz["questions"]


def _q(question, *answers, response_type="single"):
    return GenQuizQuestion(
        question=question, response_type=response_type,
        answers=[GenQuizAnswer(answer=a, correct=c) for a, c in answers],
    )


def test_to_block_quiz_drops_questions_a_learner_cannot_answer():
    generated = GeneratedQuiz(questions=[
        _q("No right answer?", ("a", False), ("b", False)),
        _q("Only one option?", ("a", True)),
        _q("   ", ("a", True), ("b", False)),
        _q("Good one?", ("yes", True), ("no", False)),
    ])
    questions = quizsvc._to_block_quiz(generated)["questions"]
    assert [q["question"] for q in questions] == ["Good one?"]


def test_to_block_quiz_drops_repeated_questions_and_options():
    generated = GeneratedQuiz(questions=[
        _q("What is 2+2?", ("4", True), ("5", False), (" 4 ", False)),
        _q("what is  2+2?", ("4", True), ("3", False)),
        _q("What is 3+3?", ("6", True), ("7", False)),
    ])
    questions = quizsvc._to_block_quiz(generated)["questions"]
    assert [q["question"] for q in questions] == ["What is 2+2?", "What is 3+3?"]
    # The duplicate "4" option is gone; the first one (correct) stays.
    assert [(a["answer"], a["correct"]) for a in questions[0]["answers"]] == [("4", True), ("5", False)]


def test_to_block_quiz_keeps_at_most_the_requested_count():
    generated = GeneratedQuiz(questions=[_q(f"Q{i}?", ("a", True), ("b", False)) for i in range(8)])
    assert len(quizsvc._to_block_quiz(generated, limit=3)["questions"]) == 3


async def test_generate_quiz_caps_to_num_questions_and_saves_the_model_shape():
    generated = GeneratedQuiz(questions=[_q(f"Q{i}?", ("a", True), ("b", False)) for i in range(6)])
    with patch.object(quizsvc, "get_chat_session_history", return_value={"aichat_uuid": "s1", "message_history": []}), \
         patch.object(quizsvc, "generate", new=AsyncMock(return_value=generated)), \
         patch.object(quizsvc, "save_message_to_history") as save:
        block, _ = await quizsvc.generate_quiz(org_id=1, prompt="p", model_name="m", num_questions=2)
    assert len(block["questions"]) == 2
    import json as _json
    turn = _json.loads(save.call_args.args[2])
    # The refine history holds what the model writes, without the stamped ids.
    assert turn == {"questions": [
        {"question": "Q0?", "response_type": "single", "answers": [{"answer": "a", "correct": True}, {"answer": "b", "correct": False}]},
        {"question": "Q1?", "response_type": "single", "answers": [{"answer": "a", "correct": True}, {"answer": "b", "correct": False}]},
    ]}
