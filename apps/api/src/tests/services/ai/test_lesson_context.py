"""What Ask AI reads about a lesson (src/services/ai/lesson_context.py) and
how the activity chat uses it: lesson text, index rows, budget, prompt, and
the queries a streamed turn runs before the model is called."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import event

from src.db.course_embeddings import CourseEmbedding
from src.db.courses.activities import Activity, ActivityRead, ActivitySubTypeEnum, ActivityTypeEnum
from src.db.organization_config import OrganizationConfig
from src.services.ai import ai as ai_service
from src.services.ai import lesson_context as lc
from src.services.ai.schemas.ai import StartActivityAIChatSession


def _text(t, marks=None):
    node = {"type": "text", "text": t}
    if marks:
        node["marks"] = marks
    return node


def _row(text, index=0, source_type="video", block_uuid=None, locator=None):
    return SimpleNamespace(
        chunk_text=text, chunk_index=index, source_type=source_type,
        block_uuid=block_uuid, locator=locator,
    )


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------


class TestSystemPrompt:
    def test_names_the_course_and_lesson_after_the_instructions(self):
        course = SimpleNamespace(name="Python 101", description="  Learn\n the   basics  ")
        activity = SimpleNamespace(name="Loops")
        prompt = lc.ask_ai_system_prompt(course, activity)

        assert prompt.startswith(lc.ASK_AI_INSTRUCTIONS)
        assert "Course: Python 101" in prompt
        assert "About the course: Learn the basics" in prompt
        assert "Lesson: Loops" in prompt
        # Grounding, honesty and language rules are part of every turn.
        assert "language of the learner's latest message" in prompt
        assert "doesn't cover the question" in prompt
        # Byte-stable: nothing per-turn, so the same lesson gives the same prompt.
        assert prompt == lc.ask_ai_system_prompt(course, activity)

    def test_long_description_is_capped_and_missing_one_left_out(self):
        long_course = SimpleNamespace(name="C", description="x" * 2_000)
        prompt = lc.ask_ai_system_prompt(long_course, SimpleNamespace(name="L"))
        assert "x" * lc.COURSE_DESCRIPTION_CHARS in prompt
        assert "x" * (lc.COURSE_DESCRIPTION_CHARS + 1) not in prompt

        bare = lc.ask_ai_system_prompt(SimpleNamespace(name="C", description=None), SimpleNamespace(name="L"))
        assert "About the course" not in bare


# ---------------------------------------------------------------------------
# Index rows back into text
# ---------------------------------------------------------------------------


class TestBlockUuids:
    def test_collects_nested_block_references(self):
        doc = {
            "type": "doc",
            "content": [
                {"type": "blockPDF", "attrs": {"blockObject": {"block_uuid": "b1"}}},
                {"type": "columns", "content": [
                    {"type": "blockVideo", "attrs": {"blockObject": {"block_uuid": "b2"}}},
                ]},
                {"type": "blockImage", "attrs": {"blockObject": {"block_uuid": ""}}},
                {"type": "blockAudio", "attrs": {"blockObject": {"block_uuid": 7}}},
            ],
        }
        assert lc.block_uuids_in(doc) == {"b1", "b2"}


class TestWithoutOverlap:
    def test_drops_the_repeated_sentences(self):
        source = "First sentence here. Second sentence follows it. Third one ends."
        previous, following = source[:48], source[21:]
        assert previous + lc.without_overlap(previous, following) == source

    def test_keeps_text_when_nothing_repeats(self):
        assert lc.without_overlap("Alpha beta gamma delta.", "Completely new text here.") == (
            "Completely new text here."
        )

    def test_short_rows_are_kept_whole(self):
        assert lc.without_overlap("anything", "short") == "short"

    def test_skips_a_false_match_before_the_real_overlap(self):
        # The probe also matches earlier in `previous`, where the rest differs.
        probe = "0123456789abcdef"
        previous = f"{probe}XX and then {probe}tail"
        following = f"{probe}tail continues"
        assert lc.without_overlap(previous, following) == " continues"


class TestLabels:
    @pytest.mark.parametrize(
        "source_type,locator,label",
        [
            ("video", {"start": 192.0}, "[Video at 03:12]"),
            ("audio_block", {"start": 3725}, "[Audio at 1:02:05]"),
            ("pdf_block", {"page": 4}, "[Document, page 4]"),
            ("document_activity", {"page": 1}, "[Document, page 1]"),
            ("dynamic_page", {"page": 1}, None),
            ("video", None, None),
            ("video", {"start": True}, None),
            ("pdf_block", {"page": "4"}, None),
            ("video", {}, None),
        ],
    )
    def test_label(self, source_type, locator, label):
        assert lc._label(source_type, locator) == label


class TestJoinIndexRows:
    def test_merges_one_segment_and_labels_each_new_one(self):
        transcript = "We start with the basics of routing. Then we look at the table itself in detail."
        rows = [
            _row(transcript[:52], 0, locator={"start": 0}),
            _row(transcript[36:], 1, locator={"start": 0}),
            _row("Second minute text.", 0, locator={"start": 60}),
            _row("A page of the handout.", 0, source_type="pdf_block", block_uuid="b1", locator={"page": 2}),
            _row("   ", 0, source_type="activity"),
        ]
        assert lc.join_index_rows(rows) == (
            f"[Video at 00:00]\n{transcript}\n\n"
            "[Video at 01:00]\nSecond minute text.\n\n"
            "[Document, page 2]\nA page of the handout."
        )

    def test_rows_of_another_block_are_not_merged(self):
        rows = [
            _row("One block.", 0, source_type="pdf_block", block_uuid="b1"),
            _row("Other block.", 1, source_type="pdf_block", block_uuid="b2"),
        ]
        assert lc.join_index_rows(rows) == "One block.\n\nOther block."


class TestFitBudget:
    def test_short_text_is_unchanged(self):
        assert lc.fit_budget("short", budget=100) == "short"

    def test_cuts_at_a_line_break_and_says_so(self):
        text = ("line of text\n" * 200)
        cut = lc.fit_budget(text, budget=1_500)
        assert cut.endswith(lc.TRUNCATED_NOTE)
        body = cut[: -len(lc.TRUNCATED_NOTE) - 1]
        assert len(body) <= 1_500 and body.endswith("line of text")

    def test_cuts_mid_text_without_a_line_break(self):
        cut = lc.fit_budget("x" * 3_000, budget=2_000)
        assert cut == "x" * 2_000 + "\n" + lc.TRUNCATED_NOTE


# ---------------------------------------------------------------------------
# Reading a lesson (database)
# ---------------------------------------------------------------------------


async def _index(db, org, course, activity, rows):
    for text, index, source_type, block_uuid, locator in rows:
        db.add(CourseEmbedding(
            org_id=org.id, course_id=course.id, activity_id=activity.id,
            activity_uuid=activity.activity_uuid, block_uuid=block_uuid,
            source_type=source_type, chunk_text=text, chunk_index=index,
            locator=locator, embedding=[0.0] * 768,
        ))
    await db.commit()


async def _video_activity(db, org, course):
    act = Activity(
        id=50, name="Routing video", activity_type=ActivityTypeEnum.TYPE_VIDEO,
        activity_sub_type=ActivitySubTypeEnum.SUBTYPE_VIDEO_HOSTED,
        content={"uri": "video.mp4"}, published=True, org_id=org.id, course_id=course.id,
        activity_uuid="activity_video", creation_date=str(datetime.now()), update_date=str(datetime.now()),
    )
    db.add(act)
    await db.commit()
    await db.refresh(act)
    return act


class TestLessonText:
    async def test_page_reads_every_text_node_in_order(self, db, activity):
        content = {"type": "doc", "content": [
            {"type": "heading", "attrs": {"level": 2}, "content": [_text("Mitochondria")]},
            {"type": "paragraph", "content": [
                _text("The "), _text("mitochondria", [{"type": "bold"}]), _text(" is the powerhouse of the cell."),
            ]},
            {"type": "bulletList", "content": [
                {"type": "listItem", "content": [{"type": "paragraph", "content": [_text("Makes ATP")]}]},
            ]},
        ]}
        text = await lc.lesson_text(ActivityRead.model_validate(activity), content, db)
        # The old reader kept only "The " of that paragraph and dropped lists.
        assert text == "## Mitochondria\nThe mitochondria is the powerhouse of the cell.\n- Makes ATP"

    async def test_page_adds_only_the_blocks_this_reader_sees(self, db, org, course, activity):
        await _index(db, org, course, activity, [
            ("Indexed page text (shared index).", 0, "dynamic_page", None, None),
            ("Handout page one.", 0, "pdf_block", "b_seen", {"page": 1}),
            ("Hidden branch handout.", 0, "pdf_block", "b_hidden", {"page": 1}),
        ])
        content = {"type": "doc", "content": [
            {"type": "paragraph", "content": [_text("Read the handout.")]},
            {"type": "blockPDF", "attrs": {"blockObject": {"block_uuid": "b_seen"}}},
        ]}
        text = await lc.lesson_text(ActivityRead.model_validate(activity), content, db)
        assert text == "Read the handout.\n\n[Document, page 1]\nHandout page one."

    async def test_page_without_blocks_runs_no_index_query(self, db, activity):
        read = ActivityRead.model_validate(activity)
        with patch.object(db, "execute", new_callable=AsyncMock) as execute:
            text = await lc.lesson_text(read, {"type": "doc", "content": [
                {"type": "paragraph", "content": [_text("Just text.")]},
            ]}, db)
        assert text == "Just text."
        execute.assert_not_awaited()

    async def test_video_reads_its_transcript_from_the_index(self, db, org, course):
        act = await _video_activity(db, org, course)
        await _index(db, org, course, act, [
            ("Hello and welcome to routing.", 0, "video", None, {"start": 0}),
            ("Tables map prefixes to hops.", 0, "video", None, {"start": 60}),
        ])
        text = await lc.lesson_text(ActivityRead.model_validate(act), act.content, db)
        assert text == (
            "[Video at 00:00]\nHello and welcome to routing.\n\n"
            "[Video at 01:00]\nTables map prefixes to hops."
        )

    async def test_nothing_readable_says_so(self, db, org, course):
        act = await _video_activity(db, org, course)
        assert await lc.lesson_text(ActivityRead.model_validate(act), act.content, db) == lc.EMPTY_LESSON_NOTE

    async def test_long_lesson_is_cut_to_the_budget(self, db, activity):
        paragraphs = [{"type": "paragraph", "content": [_text(f"Paragraph {i} " + "word " * 40)]} for i in range(400)]
        text = await lc.lesson_text(
            ActivityRead.model_validate(activity), {"type": "doc", "content": paragraphs}, db
        )
        assert len(text) <= lc.LESSON_CHAR_BUDGET + len(lc.TRUNCATED_NOTE) + 1
        assert text.endswith(lc.TRUNCATED_NOTE)

    async def test_no_index_without_pgvector_or_an_id(self, db, activity):
        read = ActivityRead.model_validate(activity)
        with patch("src.core.migrations.pgvector_available", return_value=False):
            assert await lc.indexed_lesson_text(read, db) == ""
        unsaved = SimpleNamespace(id=None, course_id=1)
        assert await lc.indexed_lesson_text(unsaved, db) == ""


# ---------------------------------------------------------------------------
# Activity chat: prompt and queries
# ---------------------------------------------------------------------------


@pytest.fixture
async def org_config(db, org):
    cfg = OrganizationConfig(org_id=org.id, config={"config_version": "1.0"})
    db.add(cfg)
    await db.commit()
    return cfg


class TestActivityChatContext:
    async def test_streamed_turn_carries_the_lesson_and_instructions(
        self, db, org, course, activity, org_config, mock_request, regular_user
    ):
        activity.content = {"type": "doc", "content": [
            {"type": "paragraph", "content": [_text("Loops repeat "), _text("code", [{"type": "code"}]), _text(".")]},
        ]}
        db.add(activity)
        await db.commit()

        with patch("src.services.security.rate_limiting.enforce_ai_rate_limit"), \
             patch.object(ai_service, "get_chat_session_history",
                          return_value={"aichat_uuid": "c1", "message_history": []}):
            ctx = await ai_service.ai_start_activity_chat_session_stream(
                mock_request, StartActivityAIChatSession(activity_uuid="activity_test", message="hi"),
                regular_user, db,
            )
        await ctx["meter"].settle(failed=True)

        assert ctx["ai_friendly_text"] == "Loops repeat code."
        assert ctx["message"] == lc.ask_ai_system_prompt(ctx["course"], ctx["activity"])
        assert ctx["user_message"] == "hi"

    async def test_streamed_turn_setup_query_count(
        self, db, engine, org, course, activity, org_config, mock_request, regular_user
    ):
        """Statements a learner's streamed turn runs before the model call:
        activity + course in one query, no author list, no organization or
        unused config reads (12 before)."""
        statements: list[str] = []

        def count(conn, cursor, statement, params, context, executemany):
            statements.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", count)
        try:
            with patch("src.services.security.rate_limiting.enforce_ai_rate_limit"), \
                 patch.object(ai_service, "get_chat_session_history",
                              return_value={"aichat_uuid": "c1", "message_history": []}):
                ctx = await ai_service.ai_start_activity_chat_session_stream(
                    mock_request, StartActivityAIChatSession(activity_uuid="activity_test", message="hi"),
                    regular_user, db,
                )
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", count)
        await ctx["meter"].settle(failed=True)

        selects = [s for s in statements if s.lstrip().upper().startswith("SELECT")]
        assert len(selects) <= 8, selects
        assert not any("FROM resourceauthor JOIN" in " ".join(s.split()) for s in selects)
        assert not any(" ".join(s.split()).startswith("SELECT organization.") for s in selects)


@pytest.fixture(autouse=True)
def _ai_credit_store(ai_credit_spy):
    """Fake credit store + usage ledger for metered AI charges (conftest)."""
    yield ai_credit_spy
