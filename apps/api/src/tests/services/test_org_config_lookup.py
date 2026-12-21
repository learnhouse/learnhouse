"""Tests for src/services/orgs/org_config_lookup.py."""

from contextlib import contextmanager
from unittest.mock import AsyncMock, Mock, patch

import pytest
from sqlalchemy import event, inspect
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlmodel.ext.asyncio.session import AsyncSession

from src.db.organization_config import OrganizationConfig
from src.services.orgs import org_config_lookup as lookup
from src.services.orgs.org_config_lookup import get_session_org_config


async def _add_config(db, org_id, config=None):
    row = OrganizationConfig(org_id=org_id, config=config or {"config_version": "1.0"})
    db.add(row)
    await db.commit()
    return row


async def test_returns_none_when_org_has_no_config(db, org):
    assert await get_session_org_config(db, org.id) is None


async def test_reuses_the_row_this_session_already_loaded(db, org):
    await _add_config(db, org.id)
    db.expunge_all()

    first = await get_session_org_config(db, org.id)
    assert first is not None

    db.execute = AsyncMock(side_effect=AssertionError("should not hit the database"))
    try:
        assert await get_session_org_config(db, org.id) is first
    finally:
        del db.execute


async def test_expired_row_is_reloaded_not_served_stale(db, org):
    row = await _add_config(db, org.id, {"config_version": "1.0", "marker": "old"})
    db.expire(row)

    fresh = await get_session_org_config(db, org.id)
    assert fresh is not None
    assert fresh.config["marker"] == "old"


async def test_does_not_return_another_orgs_config(db, org):
    await _add_config(db, org.id)
    await get_session_org_config(db, org.id)
    assert await get_session_org_config(db, org.id + 999) is None


async def test_non_session_double_falls_back_to_query():
    row = OrganizationConfig(org_id=1, config={})
    result = Mock()
    result.scalars.return_value.first.return_value = row
    session = Mock()
    session.execute = AsyncMock(return_value=result)
    assert await get_session_org_config(session, 1) is row
    session.execute.assert_awaited_once()


# ---------------------------------------------------------------------------
# Redis layer: a cached copy saves the SELECT across requests
# ---------------------------------------------------------------------------

_GET = "src.services.orgs.cache.get_cached_org_config"
_SET = "src.services.orgs.cache.set_cached_org_config"


def _no_db(db):
    db.execute = AsyncMock(side_effect=AssertionError("should not hit the database"))


def _raw(org_id, row_id=123, **config):
    return {
        "id": row_id,
        "org_id": org_id,
        "config": {"config_version": "2.0", **config},
        "creation_date": "2026-01-01",
        "update_date": "2026-01-01",
    }


async def test_cache_hit_skips_the_query_and_is_reused_within_the_session(db, org):
    _no_db(db)
    with patch(_GET, return_value=_raw(org.id, plan="pro")) as cache_get:
        try:
            first = await get_session_org_config(db, org.id)
            again = await get_session_org_config(db, org.id)
        finally:
            del db.execute
    assert first is again
    assert first.config["plan"] == "pro" and first.org_id == org.id
    cache_get.assert_called_once_with(org.id)


async def test_cache_miss_queries_once_and_fills_the_cache(db, org):
    await _add_config(db, org.id, {"config_version": "2.0", "plan": "standard"})
    db.expunge_all()
    with patch(_GET, return_value=None), patch(_SET) as cache_set:
        row = await get_session_org_config(db, org.id)
    assert row.config["plan"] == "standard"
    cache_set.assert_called_once()
    org_id, payload = cache_set.call_args.args
    assert org_id == org.id and payload["config"]["plan"] == "standard"


async def test_cache_fill_failure_still_returns_the_row(db, org):
    await _add_config(db, org.id)
    db.expunge_all()
    with patch(_GET, return_value=None), patch(_SET, side_effect=RuntimeError("down")):
        assert await get_session_org_config(db, org.id) is not None


@pytest.mark.parametrize(
    "raw",
    [
        "not-a-dict",
        _raw(999),  # another org's entry must never be served
        {"id": 1, "org_id": "ORG", "config": "not-a-dict"},
    ],
)
async def test_unusable_cache_entries_fall_back_to_the_database(db, org, raw):
    if isinstance(raw, dict) and raw["org_id"] == "ORG":
        raw["org_id"] = org.id
    await _add_config(db, org.id, {"config_version": "1.0", "marker": "db"})
    db.expunge_all()
    with patch(_GET, return_value=raw), patch(_SET):
        row = await get_session_org_config(db, org.id)
    assert row is not None and row.config["marker"] == "db"


async def test_session_row_wins_over_the_cached_copy(db, org):
    # A request that is changing the config must see its own row, not Redis.
    live = await _add_config(db, org.id, {"config_version": "2.0", "plan": "pro"})
    live.config = {"config_version": "2.0", "plan": "enterprise"}
    _no_db(db)
    with patch(_GET, return_value=_raw(org.id, row_id=live.id, plan="pro")):
        try:
            assert await get_session_org_config(db, org.id) is live
        finally:
            del db.execute


async def test_session_row_loaded_after_the_copy_wins_too(db, org):
    stored = await _add_config(db, org.id, {"config_version": "2.0", "plan": "pro"})
    row_id = stored.id
    db.expunge_all()
    del stored
    with patch(_GET, return_value=_raw(org.id, row_id=row_id, plan="pro")):
        copy = await get_session_org_config(db, org.id)
    assert inspect(copy).transient

    from sqlmodel import select
    live = (await db.execute(select(OrganizationConfig).where(OrganizationConfig.id == row_id))).scalars().first()
    with patch(_GET, side_effect=AssertionError("copy still fresh, no Redis read")):
        assert await get_session_org_config(db, org.id) is live


async def test_cached_copy_expires_after_a_few_seconds(db, org, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(lookup.time, "monotonic", lambda: clock[0])
    with patch(_GET, return_value=_raw(org.id, plan="pro")) as cache_get:
        first = await get_session_org_config(db, org.id)
        clock[0] += lookup._CACHED_COPY_SECONDS + 1
        second = await get_session_org_config(db, org.id)
    assert first is not second
    assert cache_get.call_count == 2


async def test_writing_the_config_drops_the_sessions_cached_copy(db, org):
    stored = await _add_config(db, org.id, {"config_version": "2.0", "plan": "pro"})
    row_id = stored.id
    db.expunge_all()
    del stored
    with patch(_GET, return_value=_raw(org.id, row_id=row_id, plan="pro")):
        await get_session_org_config(db, org.id)
    assert org.id in db.sync_session.info[lookup._CACHED_INFO_KEY]

    from sqlmodel import select
    row = (await db.execute(select(OrganizationConfig).where(OrganizationConfig.id == row_id))).scalars().first()
    row.config = {"config_version": "2.0", "plan": "enterprise"}
    db.add(row)
    await db.commit()
    del row
    assert org.id not in db.sync_session.info[lookup._CACHED_INFO_KEY]


async def test_writing_without_a_cached_copy_is_fine(db, org):
    row = await _add_config(db, org.id)
    row.config = {"config_version": "1.0", "marker": "new"}
    db.add(row)
    await db.commit()
    assert lookup._CACHED_INFO_KEY not in db.sync_session.info


def test_session_row_lookup_handles_missing_ids_and_errors():
    assert lookup._session_row(Mock(), None) is None
    broken = Mock()
    broken.sync_session.identity_map.get.side_effect = RuntimeError("boom")
    assert lookup._session_row(broken, 5) is None


# ---------------------------------------------------------------------------
# Query count: the gates of a second request read the config from Redis
# ---------------------------------------------------------------------------


@contextmanager
def _config_selects(engine):
    seen: list[str] = []

    def _record(conn, cursor, statement, *args):
        if "FROM organizationconfig" in statement:
            seen.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _record)
    try:
        yield seen
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _record)


async def test_second_request_runs_no_config_select(engine, db, org):
    from src.security.features_utils.plan_check import get_org_plan
    from src.services.orgs.auth_policy import get_org_auth_policy
    from src.services.orgs.mfa_policy import get_org_mfa_policy

    await _add_config(db, org.id, {"config_version": "2.0", "plan": "pro"})
    store: dict = {}
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _request_gates():
        async with factory() as session:
            await get_org_mfa_policy(session, org.id)
            await get_org_auth_policy(session, org.id)
            return await get_org_plan(org.id, session)

    with patch(_GET, side_effect=store.get), \
            patch(_SET, side_effect=store.__setitem__):
        with _config_selects(engine) as first:
            assert await _request_gates() == "pro"
        with _config_selects(engine) as second:
            assert await _request_gates() == "pro"

    # Before the Redis layer each request ran one SELECT for its gates.
    assert len(first) == 1
    assert second == []


async def test_session_without_sync_session_just_queries():
    row = OrganizationConfig(org_id=1, config={})
    result = Mock()
    result.scalars.return_value.first.return_value = row

    class _Bare:
        execute = AsyncMock(return_value=result)

    assert await get_session_org_config(_Bare(), 1) is row
    lookup.remember_org_config(_Bare(), 1, row)  # nothing to pin into; no error


async def test_remembered_row_is_served_without_a_query(db, org):
    row = await _add_config(db, org.id)
    lookup.remember_org_config(db, org.id, row)
    lookup.remember_org_config(db, org.id + 1, row)  # wrong org: ignored
    _no_db(db)
    try:
        assert await get_session_org_config(db, org.id) is row
    finally:
        del db.execute
    assert org.id + 1 not in db.sync_session.info[lookup._INFO_KEY]
