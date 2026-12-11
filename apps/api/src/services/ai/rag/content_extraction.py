"""Course text extraction for AI features that read content directly.

The extractors live in ``sources``; this module keeps the helpers other AI
features (quiz, scenario and assignment generation) import.
"""

from typing import AsyncIterator

from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.courses.activities import Activity
from src.services.ai.rag.formats import is_safe_content_path as _is_safe_content_path  # noqa: F401
from src.services.ai.rag.sources import extract
from src.services.ai.rag.sources.dynamic import (  # noqa: F401
    MAX_HEADING_LEVEL,
    _walk_prosemirror_node,
    extract_text_from_prosemirror,
)
from src.services.ai.rag.types import ContentRef


async def _ordered_activity_ids(course_id: int, org_id: int, db_session: AsyncSession) -> list[int]:
    """The course's activities in reading order (chapter order, then order in
    the chapter), followed by any not linked to a chapter."""
    from src.db.courses.chapter_activities import ChapterActivity
    from src.db.courses.course_chapters import CourseChapter

    linked = (await db_session.execute(
        select(ChapterActivity.activity_id)
        .join(Activity, Activity.id == ChapterActivity.activity_id)
        .join(
            CourseChapter,
            (CourseChapter.chapter_id == ChapterActivity.chapter_id)
            & (CourseChapter.course_id == course_id),
        )
        .where(Activity.course_id == course_id, Activity.org_id == org_id)
        .order_by(CourseChapter.order, ChapterActivity.order, ChapterActivity.id)
    )).scalars().all()
    all_ids = (await db_session.execute(
        select(Activity.id)
        .where(Activity.course_id == course_id, Activity.org_id == org_id)
        .order_by(Activity.id)
    )).scalars().all()
    ordered = list(dict.fromkeys(linked))
    seen = set(ordered)
    return ordered + [i for i in all_ids if i not in seen]


async def iter_course_content(
    course_id: int,
    org_id: int,
    db_session: AsyncSession,
    *,
    translations: bool = True,
) -> AsyncIterator[dict]:
    """The text of each activity in a course, in reading order, one item per
    activity, extracted lazily: a caller that only needs the first few
    thousand characters stops early instead of extracting every lesson (each
    one several queries, and file reads for documents).

    Items are ``{text, activity_id, activity_uuid, activity_name,
    chapter_name, course_name}``. ``translations=False`` leaves out the
    published translations of a page (its other-language copies). Reads
    stored transcripts but never starts a transcription.
    """
    for activity_id in await _ordered_activity_ids(course_id, org_id, db_session):
        extraction = await extract(ContentRef.activity(activity_id), db_session)
        if extraction is None:
            continue
        segments = [
            s for s in extraction.segments
            if translations or not (s.locator or {}).get("locale")
        ]
        yield {
            "text": "\n\n".join(s.text for s in segments),
            "activity_id": extraction.activity_id,
            "activity_uuid": extraction.activity_uuid,
            "activity_name": extraction.activity_name,
            "chapter_name": extraction.chapter_name,
            "course_name": extraction.course_name,
        }


async def extract_all_course_content(
    course_id: int,
    org_id: int,
    db_session: AsyncSession,
) -> list[dict]:
    """The text of every activity in a course, one item per activity, in
    reading order (see ``iter_course_content``)."""
    return [item async for item in iter_course_content(course_id, org_id, db_session)]
