"""OrganizationConfig lookup for read-only callers.

Nearly every request reads its org's config, often several times: the MFA
gate, the auth-method gate, the plan and feature checks, then the endpoint
itself. Two layers keep that off the database:

* Within a session, an ORM select for a row the session already loaded hands
  back that same instance from the identity map without refreshing it. The
  identity map only holds weak references though, and the gates drop the row
  as soon as they've read their policy out of it, so we pin the row in
  ``session.info``. A row that was expired, deleted or detached since is
  reloaded.
* Across requests, the row is read through the org config Redis cache
  (``src.services.orgs.cache``). Every committed ORM write to an
  OrganizationConfig row deletes that entry (see
  ``_register_cache_invalidation_hooks``), so a cached copy is at most one TTL
  old only for writes that bypass the ORM (SQL migrations).

A row that came from Redis is a plain, transient OrganizationConfig: it is
for reading only. Code that changes the config must select the row itself.
When the session already holds the persistent row (say the request is
updating it), that row wins over the cached copy, so a request always sees
its own pending changes.
"""

import logging
import time
from typing import Optional

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from src.core.redis import off_loop
from src.db.organization_config import OrganizationConfig

logger = logging.getLogger(__name__)

_INFO_KEY = "org_config_rows"
_CACHED_INFO_KEY = "org_config_cached_rows"

# How long one session keeps reusing a copy it read from Redis. Requests are
# far shorter; this only bounds long-lived sessions (SSE streams, workers) so
# they pick up config changes about as fast as the Redis TTL would.
_CACHED_COPY_SECONDS = 10.0


def _session_info(db_session: AsyncSession) -> Optional[dict]:
    try:
        info = db_session.sync_session.info
    except Exception:
        # Not a real AsyncSession (e.g. a test double); just query.
        return None
    if not isinstance(info, dict):
        return None
    return info


def _pinned_rows(db_session: AsyncSession) -> Optional[dict]:
    info = _session_info(db_session)
    if info is None:
        return None
    return info.setdefault(_INFO_KEY, {})


def _still_valid(db_session: AsyncSession, row: OrganizationConfig) -> bool:
    state = inspect(row)
    return not (
        state.expired_attributes
        or state.deleted
        or state.was_deleted
        or state.detached
        or state.session is not db_session.sync_session
    )


def _session_row(db_session: AsyncSession, row_id) -> Optional[OrganizationConfig]:
    """The persistent row with this primary key, if the session holds it."""
    if row_id is None:
        return None
    try:
        key = inspect(OrganizationConfig).identity_key_from_primary_key((row_id,))
        row = db_session.sync_session.identity_map.get(key)
    except Exception:
        return None
    if isinstance(row, OrganizationConfig) and _still_valid(db_session, row):
        return row
    return None


def _from_redis(org_id: int) -> Optional[OrganizationConfig]:
    from src.services.orgs.cache import get_cached_org_config

    raw = get_cached_org_config(org_id)
    # Never serve another org's entry, or one without a usable config blob.
    if not isinstance(raw, dict) or raw.get("org_id") != org_id or not isinstance(raw.get("config"), dict):
        return None
    return OrganizationConfig(**raw)


def _to_redis(org_id: int, row: OrganizationConfig) -> None:
    from src.services.orgs.cache import set_cached_org_config

    try:
        set_cached_org_config(org_id, row.model_dump(mode="json"))
    except Exception:
        logger.debug("Could not cache org config for org_id=%s", org_id, exc_info=True)


async def get_session_org_config(
    db_session: AsyncSession, org_id: int
) -> Optional[OrganizationConfig]:
    """Return the org's config row for reading, without a query when the
    session or the Redis cache already has it. Do not modify the result."""
    info = _session_info(db_session)
    if info is None:
        statement = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
        return (await db_session.execute(statement)).scalars().first()

    pinned = info.setdefault(_INFO_KEY, {})
    row = pinned.get(org_id)
    if row is not None and _still_valid(db_session, row):
        return row

    cached_rows = info.setdefault(_CACHED_INFO_KEY, {})
    entry = cached_rows.get(org_id)
    if entry is not None:
        copy, read_at = entry
        live = _session_row(db_session, copy.id)
        if live is not None:
            pinned[org_id] = live
            return live
        if time.monotonic() - read_at < _CACHED_COPY_SECONDS:
            return copy
        cached_rows.pop(org_id, None)

    # Off the event loop: this runs on most requests, and the client is blocking.
    copy = await off_loop(_from_redis, org_id)
    if copy is not None:
        live = _session_row(db_session, copy.id)
        if live is not None:
            pinned[org_id] = live
            return live
        cached_rows[org_id] = (copy, time.monotonic())
        return copy

    statement = select(OrganizationConfig).where(OrganizationConfig.org_id == org_id)
    row = (await db_session.execute(statement)).scalars().first()
    if row is None:
        pinned.pop(org_id, None)
    else:
        pinned[org_id] = row
        await off_loop(_to_redis, org_id, row)
    return row


def _drop_cached_copy(mapper, connection, target) -> None:
    """A session that writes an org's config stops serving the Redis copy it
    read earlier, even once it no longer holds the written row."""
    # Mapper events fire inside a flush, so the target always has a session.
    cached_rows = Session.object_session(target).info.get(_CACHED_INFO_KEY)
    if cached_rows:
        cached_rows.pop(target.org_id, None)


for _event in ("after_insert", "after_update", "after_delete"):
    event.listen(OrganizationConfig, _event, _drop_cached_copy)


def remember_org_config(db_session: AsyncSession, org_id: int, row: Optional[OrganizationConfig]) -> None:
    """Pin a config row a caller loaded itself (e.g. joined onto another
    query), so the gates later in the request don't select it again."""
    pinned = _pinned_rows(db_session)
    if pinned is not None and row is not None and row.org_id == org_id:
        pinned[org_id] = row
