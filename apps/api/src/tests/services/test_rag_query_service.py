"""Retrieval output: citable sources and labelled context for the model."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from src.services.ai.rag import query_service
from src.services.ai.rag.types import Source


def _row(**overrides):
    row = {
        "id": 1, "course_id": 1, "activity_id": 7, "activity_uuid": "activity_7", "activity_name": "Lecture",
        "chapter_name": "Week 1", "course_name": "Biology", "course_uuid": "course_bio", "source_type": "video",
        "block_uuid": None, "locator": {"start": 192.4}, "chunk_text": "Mitochondria make ATP.", "distance": 0.25,
    }
    row.update(overrides)
    return SimpleNamespace(**row)


class TestSourceFromRow:
    def test_maps_every_field(self):
        source = query_service.source_from_row(_row())
        assert source.to_dict() == {
            "source_type": "video", "course_uuid": "course_bio", "course_name": "Biology",
            "chapter_name": "Week 1", "activity_uuid": "activity_7", "activity_name": "Lecture",
            "block_uuid": None, "locator": {"start": 192.4}, "title": "Lecture",
            "snippet": "Mitochondria make ATP.", "similarity": 0.75,
        }

    def test_course_and_chapter_rows_are_titled_by_what_they_describe(self):
        chapter = query_service.source_from_row(
            _row(activity_id=None, activity_uuid="", activity_name="", source_type="chapter", locator=None)
        )
        assert (chapter.activity_uuid, chapter.title) == (None, "Week 1")
        course = query_service.source_from_row(
            _row(activity_id=None, activity_uuid="", activity_name="", chapter_name="", source_type="course")
        )
        assert course.title == "Biology"

    def test_locator_stored_as_text_is_decoded(self):
        source = query_service.source_from_row(_row(locator=json.dumps({"page": 3}), distance=None))
        assert (source.locator, source.similarity) == ({"page": 3}, None)

    def test_snippet_is_capped(self):
        assert len(query_service.source_from_row(_row(chunk_text="x" * 1000)).snippet) == query_service.SNIPPET_CHARS


class TestLabels:
    def test_format_timestamp(self):
        assert query_service.format_timestamp(0) == "00:00"
        assert query_service.format_timestamp(192.9) == "03:12"
        assert query_service.format_timestamp(3725) == "1:02:05"

    def test_source_label(self):
        label = query_service.source_label
        assert label(Source("video", "c", "C", title="Intro", locator={"start": 75})) == 'Video "Intro" at 01:15'
        assert label(Source("document_activity", "c", "C", title="Guide", locator={"page": 4})) == 'PDF "Guide", page 4'
        assert label(Source("chapter", "c", "C", title="Week 1")) == 'Chapter "Week 1"'
        assert label(Source("something_new", "c", "C", title="X")) == 'Content "X"'


def _db(rows, version="0.8.2"):
    """A session stub answering the pgvector version probe, SET LOCAL and the search."""
    executed = []

    async def execute(statement, params=None):
        sql = str(statement)
        executed.append(sql)
        if "pg_extension" in sql:
            return SimpleNamespace(scalar=lambda: version)
        return SimpleNamespace(fetchall=lambda: rows)

    return SimpleNamespace(execute=execute, executed=executed)


class TestHnswTuning:
    """A filtered HNSW search must return its LIMIT, not whatever survives
    the org/course filter out of the index's first 40 candidates."""

    async def _search(self, db):
        with patch.object(query_service, "embed_single_text", new=AsyncMock(return_value=[0.0, 1.0])), \
             patch.object(query_service, "filter_readable_chunks", new=AsyncMock(side_effect=lambda r, *_: list(r))):
            return await query_service.search_course_content("q", 1, db, SimpleNamespace(course_ids=[1]))

    async def test_pgvector_08_scans_iteratively_and_rows_are_reordered(self, monkeypatch):
        monkeypatch.setattr(query_service, "_iterative_scan", None)
        rows = [_row(id=1, chunk_text="a", distance=0.3), _row(id=2, chunk_text="b", distance=0.1),
                _row(id=3, chunk_text="c", distance=None)]
        db = _db(rows)
        found = await self._search(db)
        assert [r.id for r in found] == [2, 1, 3]
        assert db.executed[1] == "SET LOCAL hnsw.iterative_scan = relaxed_order"
        assert "ORDER BY ce.embedding <=> :query_embedding" in db.executed[2]

        # The version is read once per process.
        again = _db(rows, version="0.1.0")
        await self._search(again)
        assert again.executed[0] == "SET LOCAL hnsw.iterative_scan = relaxed_order"

    @pytest.mark.parametrize("version", ["0.7.4", None, "dev"])
    async def test_older_pgvector_widens_the_candidate_list(self, monkeypatch, version):
        monkeypatch.setattr(query_service, "_iterative_scan", None)
        db = _db([], version=version)
        await self._search(db)
        assert db.executed[1] == f"SET LOCAL hnsw.ef_search = {query_service.FALLBACK_EF_SEARCH}"

    def test_version_parsing(self):
        assert query_service._version("0.8.2") == (0, 8, 2) >= (0, 8)
        assert query_service._version("0.10.0") > (0, 8)
        assert query_service._version("0.7.4") < (0, 8)


class TestPick:
    def test_keeps_rank_order_up_to_top_k(self):
        rows = [_row(id=i, chunk_text=f"text {i}") for i in range(6)]
        assert [r.id for r in query_service.pick(rows, 5)] == [0, 1, 2, 3, 4]

    def test_drops_repeated_text_and_backfills(self):
        rows = [
            _row(id=1, chunk_text="Same passage."),
            _row(id=2, activity_id=8, chunk_text=" Same passage.\n"),  # a copied lesson
            _row(id=3, chunk_text="Other passage."),
        ]
        assert [r.id for r in query_service.pick(rows, 2)] == [1, 3]

    def test_summary_row_gives_way_to_a_passage_of_the_same_activity(self):
        summary = dict(source_type="activity", locator=None)
        rows = [
            _row(id=1, chunk_text="Activity: Lecture", **summary),
            _row(id=2, chunk_text="Mitochondria make ATP."),
            _row(id=3, activity_id=9, chunk_text="Activity: Lab", **summary),  # no passage of 9: kept
            _row(id=4, activity_id=10, chunk_text="Cells divide."),
        ]
        assert [r.id for r in query_service.pick(rows, 3)] == [2, 3, 4]

    def test_summary_dropped_once_a_backfilled_passage_covers_it(self):
        summary = dict(source_type="activity", locator=None)
        rows = [
            _row(id=1, chunk_text="Activity: Lecture", **summary),
            _row(id=2, activity_id=8, chunk_text="Activity: Lab", **summary),
            _row(id=3, chunk_text="Mitochondria make ATP."),
            _row(id=4, activity_id=8, chunk_text="Lab safety first."),
            _row(id=5, activity_id=11, chunk_text="Spare."),
        ]
        # Dropping 1 lets 4 in, which then makes 2 redundant too.
        assert [r.id for r in query_service.pick(rows, 3)] == [3, 4, 5]

    def test_translations_and_course_rows_are_not_summaries(self):
        rows = [
            _row(id=1, source_type="activity", locator={"locale": "fr"}, chunk_text="Les mitochondries."),
            _row(id=2, activity_id=None, source_type="course", locator=None, chunk_text="Course: Biology"),
            _row(id=3, chunk_text="Mitochondria make ATP."),
        ]
        assert [r.id for r in query_service.pick(rows, 5)] == [1, 2, 3]

    async def test_search_picks_from_the_readable_rows(self, monkeypatch):
        monkeypatch.setattr(query_service, "_iterative_scan", True)
        rows = [_row(id=1, chunk_text="a"), _row(id=2, chunk_text="a"), _row(id=3, chunk_text="b")]
        db = _db(rows)
        scope = SimpleNamespace(course_ids=[1])
        with patch.object(query_service, "embed_single_text", new=AsyncMock(return_value=[0.0, 1.0])), \
             patch.object(query_service, "filter_readable_chunks", new=AsyncMock(side_effect=lambda r, *_: list(r))):
            found = await query_service.search_course_content("q", 1, db, scope, top_k=2)
        assert [r.id for r in found] == [1, 3]

    async def test_search_without_courses_skips_the_embedding(self):
        with patch.object(query_service, "embed_single_text", new=AsyncMock()) as embed:
            assert await query_service.search_course_content("q", 1, None, SimpleNamespace(course_ids=[])) == []
        embed.assert_not_awaited()


class TestQueryCourseRag:
    async def test_numbers_sources_per_place_and_labels_context(self):
        rows = [
            _row(chunk_text="first"),
            _row(chunk_text="second", locator={"start": 900}),  # same video: same number
            _row(activity_id=None, activity_uuid="", activity_name="", chapter_name="", source_type="course",
                 locator=None, chunk_text="course one"),
            # The course row of another course must not merge with the first one.
            _row(activity_id=None, activity_uuid="", activity_name="", chapter_name="", source_type="course",
                 locator=None, course_uuid="course_chem", course_name="Chemistry", chunk_text="course two"),
        ]
        scope = SimpleNamespace(course_ids=[1])
        with patch.object(query_service, "search_course_content", new=AsyncMock(return_value=rows)):
            result = await query_service.query_course_rag("q", 1, None, scope)

        assert [s["title"] for s in result["sources"]] == ["Lecture", "Biology", "Chemistry"]
        # The best-ranked chunk's moment is the one cited.
        assert result["sources"][0]["locator"] == {"start": 192.4}
        parts = result["context"].split("\n\n---\n\n")
        assert parts[0] == '[Source 1] Video "Lecture" at 03:12\nfirst'
        assert parts[1] == '[Source 1] Video "Lecture" at 15:00\nsecond'
        assert parts[2].startswith('[Source 2] Course "Biology"')
        assert parts[3].startswith('[Source 3] Course "Chemistry"')

    async def test_nothing_found(self):
        with patch.object(query_service, "search_course_content", new=AsyncMock(return_value=[])):
            assert await query_service.query_course_rag("q", 1, None, SimpleNamespace(course_ids=[1])) == {
                "context": "", "sources": [],
            }
