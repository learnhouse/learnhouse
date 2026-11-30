"""
RAG query service.

Handles vector similarity search and streaming LLM responses
grounded in course content.
"""

import json
import logging
from typing import Optional

from sqlalchemy import bindparam, text
from sqlmodel.ext.asyncio.session import AsyncSession

from src.services.ai.rag.access import RagAccessScope, filter_readable_chunks
from src.services.ai.rag.embedding_service import embed_single_text
from src.services.ai.rag.types import Source, SourceType

logger = logging.getLogger(__name__)

TOP_K = 5
OVERFETCH_FACTOR = 4
SNIPPET_CHARS = 280
# Candidates the HNSW index visits per search when iterative scans are not
# available (pgvector < 0.8); its default of 40 starves filtered searches.
FALLBACK_EF_SEARCH = 100

# Whether pgvector can keep scanning the HNSW index until enough rows pass
# the org/course filter (0.8+). Read once per process.
_iterative_scan: Optional[bool] = None

_KIND_LABELS = {
    SourceType.COURSE.value: "Course",
    SourceType.CHAPTER.value: "Chapter",
    SourceType.PAGE.value: "Page",
    SourceType.DOCUMENT.value: "PDF",
    SourceType.PDF_BLOCK.value: "PDF",
    SourceType.IMAGE_BLOCK.value: "Image",
    SourceType.AUDIO_BLOCK.value: "Audio",
    SourceType.VIDEO_BLOCK.value: "Video",
    SourceType.VIDEO.value: "Video",
    SourceType.ASSIGNMENT.value: "Assignment",
    SourceType.SCORM.value: "SCORM module",
    SourceType.CUSTOM.value: "Activity",
    SourceType.CUSTOM_BLOCK.value: "Activity",
    SourceType.ACTIVITY.value: "Activity",
}


async def search_course_content(
    question: str,
    org_id: int,
    db_session: AsyncSession,
    scope: RagAccessScope,
    top_k: int = TOP_K,
) -> list:
    """Rows most similar to the question that the caller may read, best first."""
    if not scope.course_ids:
        return []

    query_embedding = await embed_single_text(question)
    embedding_str = "[" + ",".join(str(v) for v in query_embedding) + "]"

    # Course-level access is enforced in SQL. Activity-level rules (drafts,
    # locks, paid access) are applied to the rows afterwards, so over-fetch to
    # keep top_k results when some of them get filtered out.
    sql = text("""
        SELECT ce.id, ce.chunk_text, ce.activity_id, ce.activity_uuid, ce.activity_name,
               ce.chapter_name, ce.course_name, ce.source_type, ce.block_uuid, ce.locator,
               ce.course_id, c.course_uuid,
               ce.embedding <=> :query_embedding AS distance
        FROM course_embedding ce
        JOIN course c ON c.id = ce.course_id
        WHERE ce.org_id = :org_id AND ce.course_id IN :course_ids
        ORDER BY ce.embedding <=> :query_embedding
        LIMIT :limit
    """).bindparams(bindparam("course_ids", expanding=True))
    params = {
        "query_embedding": embedding_str,
        "org_id": org_id,
        "course_ids": scope.course_ids,
        "limit": top_k * OVERFETCH_FACTOR,
    }

    await _tune_hnsw(db_session)
    rows = (await db_session.execute(sql, params)).fetchall()
    # Iterative scans return rows in roughly, not strictly, distance order.
    rows = sorted(rows, key=lambda row: (row.distance is None, row.distance or 0.0))
    return pick(await filter_readable_chunks(rows, scope, db_session), top_k)


async def _tune_hnsw(db_session: AsyncSession) -> None:
    """Make a filtered HNSW search return its LIMIT.

    The index hands back its ``ef_search`` (40) nearest rows across every org,
    and Postgres filters them afterwards: when the caller's courses are a
    slice of the table, fewer than LIMIT rows (sometimes none) survive. With
    pgvector 0.8+ the scan continues until enough rows pass the filter;
    older versions get a wider candidate list instead. ``SET LOCAL`` ends
    with the transaction, so nothing leaks to other requests."""
    global _iterative_scan
    if _iterative_scan is None:
        version = (await db_session.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        )).scalar()
        _iterative_scan = _version(version) >= (0, 8)
    if _iterative_scan:
        await db_session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    else:
        await db_session.execute(text(f"SET LOCAL hnsw.ef_search = {FALLBACK_EF_SEARCH}"))


def _version(raw) -> tuple[int, ...]:
    """'0.8.2' -> (0, 8, 2); anything unreadable sorts lowest."""
    try:
        return tuple(int(part) for part in str(raw).split("."))
    except ValueError:
        return (0,)


def _is_activity_summary(row) -> bool:
    # The "Activity: <name>" row every activity gets (translations share the
    # source type but carry a locale).
    return row.source_type == SourceType.ACTIVITY.value and not row.locator


def pick(rows: list, top_k: int) -> list:
    """The best ``top_k`` rows that each add something.

    Drops a chunk whose exact text ranked higher elsewhere (copied lessons,
    repeated blocks), and an activity's name-only summary row when one of
    that activity's own passages is picked anyway: the passage's citation
    already names the activity. Freed slots go to the next best rows.
    """
    seen: set[str] = set()
    distinct = []
    for row in rows:
        text = (row.chunk_text or "").strip()
        if text not in seen:
            seen.add(text)
            distinct.append(row)
    while True:
        chosen = distinct[:top_k]
        covered = {row.activity_id for row in chosen if not _is_activity_summary(row)}
        redundant = {
            id(row) for row in chosen
            if _is_activity_summary(row) and row.activity_id in covered
        }
        if not redundant:
            return chosen
        distinct = [row for row in distinct if id(row) not in redundant]


def source_from_row(row) -> Source:
    locator = row.locator
    if isinstance(locator, str):  # JSON columns come back as text on some drivers
        locator = json.loads(locator)
    return Source(
        source_type=row.source_type,
        course_uuid=row.course_uuid,
        course_name=row.course_name,
        chapter_name=row.chapter_name or "",
        activity_uuid=row.activity_uuid or None,
        activity_name=row.activity_name or "",
        block_uuid=row.block_uuid,
        locator=locator or None,
        title=row.activity_name or row.chapter_name or row.course_name,
        snippet=(row.chunk_text or "")[:SNIPPET_CHARS],
        similarity=round(1 - float(row.distance), 4) if row.distance is not None else None,
    )


def format_timestamp(seconds: float) -> str:
    """192 -> "03:12", 3725 -> "1:02:05"."""
    total = int(seconds)
    hours, minutes, secs = total // 3600, total % 3600 // 60, total % 60
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def source_label(source: Source) -> str:
    """Short description of where a source points, for the model's context."""
    label = f'{_KIND_LABELS.get(source.source_type, "Content")} "{source.title}"'
    locator = source.locator or {}
    if "start" in locator:
        return f"{label} at {format_timestamp(locator['start'])}"
    if "page" in locator:
        return f"{label}, page {locator['page']}"
    return label


async def query_course_rag(
    question: str,
    org_id: int,
    db_session: AsyncSession,
    scope: RagAccessScope,
    top_k: int = TOP_K,
) -> dict:
    """
    Retrieve relevant course content via vector similarity search.

    Returns ``{context, sources}``: the numbered context for the model and the
    deduplicated sources (as dicts) its [N] citations refer to.
    """
    rows = await search_course_content(question, org_id, db_session, scope, top_k)

    context_parts = []
    sources: list[Source] = []
    numbers: dict[tuple, int] = {}
    for row in rows:
        # One number per place (course, activity, block); the best-ranked chunk wins
        # the locator, so the citation opens at the most relevant moment.
        source = source_from_row(row)
        key = (row.course_uuid, row.activity_uuid, row.source_type, row.block_uuid)
        if key not in numbers:
            sources.append(source)
            numbers[key] = len(sources)
        context_parts.append(f"[Source {numbers[key]}] {source_label(source)}\n{row.chunk_text}")

    return {
        "context": "\n\n---\n\n".join(context_parts),
        "sources": [source.to_dict() for source in sources],
    }


