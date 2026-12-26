"""Library listings check every item they show without a query per item.

Runs against the real RBAC checker and an in-memory database, counting the
statements each listing sends.
"""

from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import event

from src.db.organization_config import OrganizationConfig
from src.db.users import AnonymousUser
from src.security.features_utils.plan_check import get_org_plan
from src.security.rbac.resource_access import ResourceAccessChecker
from src.services.orgs.org_config_lookup import get_session_org_config


def _now():
    return str(datetime.now())


@contextmanager
def _statements(db):
    seen: list[str] = []

    def _record(conn, cursor, statement, *args):
        seen.append(" ".join(statement.split()))

    engine = db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", _record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", _record)


@pytest.mark.asyncio
async def test_prime_skips_authorship_for_anonymous_callers(db, org, mock_request):
    checker = ResourceAccessChecker(mock_request, db, AnonymousUser())
    resource = SimpleNamespace(media_uuid="media_x", org_id=org.id)

    with _statements(db) as statements:
        await checker.prime([resource], "media_uuid")

    assert statements == []
    assert checker._resource_cache == {"media_x": resource}
    assert checker._author_cache == {}


@pytest.mark.asyncio
async def test_org_plan_reuses_the_config_the_request_already_loaded(db, org):
    db.add(OrganizationConfig(
        org_id=org.id, config={"config_version": "2.0", "plan": "pro"},
        creation_date=_now(), update_date=_now(),
    ))
    await db.commit()
    await get_session_org_config(db, org.id)

    with _statements(db) as statements:
        plan = await get_org_plan(org.id, db)

    assert plan == "pro"
    assert statements == []


@pytest.mark.asyncio
async def test_org_plan_without_config_is_free(db, org):
    # A missing config row reads as the free plan (logged), not a 404.
    assert await get_org_plan(org.id, db) == "free"


@pytest.mark.asyncio
async def test_activity_feature_gate_loads_org_config_with_the_activity(db, org, activity, mock_request):
    from src.security.features_utils.dependencies import require_courses_feature

    db.add(OrganizationConfig(org_id=org.id, config={"config_version": "2.0"}))
    await db.commit()
    mock_request.scope["path_params"] = {"activity_uuid": activity.activity_uuid}

    with patch("src.security.features_utils.resolve.resolve_feature", return_value={"enabled": True}):
        with _statements(db) as statements:
            assert await require_courses_feature(mock_request, db) is True
            assert await get_session_org_config(db, org.id) is not None

    assert len(statements) == 1
    assert "JOIN organizationconfig" in statements[0]


