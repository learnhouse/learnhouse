"""Tells the content index that something changed.

The index behind AI search is an optional feature. Content services call these
after a commit; on an install without the feature they do nothing.
"""

from typing import Optional

from src.core.ee_hooks import get_ee_module


def _queue():
    return get_ee_module("ee.services.ai.rag.queue")


def index_activity(activity_id: Optional[int], *, transcribe: bool = False) -> None:
    """Re-index one activity soon. ``transcribe=True`` only where new media
    was uploaded."""
    queue = _queue()
    if queue is not None:
        queue.index_activity(activity_id, transcribe=transcribe)


def index_course(course_id: Optional[int]) -> None:
    """Re-index a course's own text soon."""
    queue = _queue()
    if queue is not None:
        queue.index_course(course_id)


async def enqueue_course(course_id: int, db, *, transcribe: bool = False) -> int:
    """Re-index a course and all of its activities. How many were queued."""
    queue = _queue()
    if queue is None:
        return 0
    return await queue.enqueue_course(course_id, db, transcribe=transcribe)
