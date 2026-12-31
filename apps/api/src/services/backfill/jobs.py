"""Registry of content backfills: work that normally happens on upload or save,
re-run for whatever predates the feature or slipped through.

Each job is idempotent and capped per run, so the periodic scheduler and the
``backfill`` CLI can run them all without piling up work:

* ``hls``: queue hosted videos that never got an HLS ladder (or failed) for
  transcoding, when HLS is enabled.
* ``removed``: delete for good the lessons taken out of a course more than
  30 days ago.

``backfill-faststart`` is deliberately not here: uploads are remuxed when they
arrive, so re-scanning the whole bucket on a schedule would only cost storage
operations. It stays a one-off CLI command.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from src.core.ee_hooks import get_ee_module

logger = logging.getLogger(__name__)

DEFAULT_HLS_LIMIT = 50
# Statuses a video is in while a transcode is already on its way; queueing it
# again would only transcode it twice.
_HLS_IN_FLIGHT = frozenset({"queued", "processing"})


def _env_limit(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class BackfillJob:
    name: str
    description: str
    run: Callable[[], Awaitable[dict]]
    enabled: Callable[[], bool] = lambda: True


async def _hls() -> dict:
    """LEARNHOUSE_BACKFILL_HLS_LIMIT caps how many videos one run queues."""
    from sqlmodel import select

    from src.core.events.database import _async_session_factory
    from src.db.courses.activities import Activity, ActivitySubTypeEnum
    from src.services.utils import hls_jobs

    async with _async_session_factory() as db:
        activities = (
            await db.execute(
                select(Activity).where(
                    Activity.activity_sub_type == ActivitySubTypeEnum.SUBTYPE_VIDEO_HOSTED
                )
            )
        ).scalars().all()
    pending = []
    for a in activities:
        hls = (a.extra_metadata or {}).get("hls") or {}
        if hls_jobs.is_settled(hls) or hls.get("status") in _HLS_IN_FLIGHT:
            continue
        if (a.content or {}).get("filename"):
            pending.append(a.activity_uuid)
    limit = _env_limit("LEARNHOUSE_BACKFILL_HLS_LIMIT", DEFAULT_HLS_LIMIT)
    batch = pending[:limit] if limit else pending
    for uuid in batch:
        hls_jobs.enqueue(uuid)
    return {"queued": len(batch), "deferred": len(pending) - len(batch)}


async def _removed() -> dict:
    from src.core.events.database import _async_session_factory
    from src.services.courses.activities.removed import purge_all_removed

    async with _async_session_factory() as db:
        return {"deleted": await purge_all_removed(db)}


def _hls_enabled() -> bool:
    from src.services.utils.hls_jobs import hls_enabled

    return hls_enabled()


CORE_JOBS: tuple[BackfillJob, ...] = (
    BackfillJob("hls", "Queue hosted videos without an HLS ladder for transcoding", _hls, _hls_enabled),
    BackfillJob("removed", "Delete lessons removed from their course more than 30 days ago", _removed),
)


def all_jobs() -> tuple[BackfillJob, ...]:
    """Core's jobs plus the ones EE adds for its own content."""
    extra = get_ee_module("ee.services.ai.backfill_jobs")
    return CORE_JOBS + (extra.jobs() if extra is not None else ())


async def run_all(only: Optional[list[str]] = None) -> dict[str, dict]:
    """Run every enabled job (or just ``only``), in order. One job failing is
    logged and reported without stopping the others."""
    results: dict[str, dict] = {}
    for job in all_jobs():
        if only and job.name not in only:
            continue
        if not job.enabled():
            results[job.name] = {"skipped": "disabled"}
            continue
        try:
            results[job.name] = await job.run()
        except Exception as exc:
            logger.exception("Backfill %s failed", job.name)
            results[job.name] = {"error": str(exc)[:200]}
    return results
