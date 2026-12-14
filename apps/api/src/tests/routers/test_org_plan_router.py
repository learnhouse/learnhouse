"""Router tests for src/routers/orgs/org_plan.py (internal plan update)."""

from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.core.events.database import get_db_session
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.routers.orgs.org_plan import internal_router

KEY = "test-internal-key"
PATH = "/api/v1/cloud_internal/update_org_plan"
HDR = {"X-Internal-Key": KEY}


@pytest.fixture(autouse=True)
def _set_key(monkeypatch):
    monkeypatch.setenv("CLOUD_INTERNAL_KEY", KEY)


@pytest.fixture
def app(db):
    app = FastAPI()
    app.include_router(internal_router, prefix="/api/v1/cloud_internal")
    app.dependency_overrides[get_db_session] = lambda: db
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


async def _add_org(db, org_id: int = 1, config: dict | None = None, with_config: bool = True):
    now = str(datetime.now())
    db.add(
        Organization(
            id=org_id,
            name="Org",
            slug=f"org-{org_id}",
            email="o@test.com",
            org_uuid=f"org_{org_id}",
            creation_date=now,
            update_date=now,
        )
    )
    if with_config:
        db.add(OrganizationConfig(org_id=org_id, config=config or {"config_version": "1.0"}))
    await db.commit()


async def test_update_plan_v1_sets_cloud_plan(client, db):
    await _add_org(db, config={"config_version": "1.0"})
    with patch(
        "src.services.plans.apply.update_org_with_config_no_auth", new=AsyncMock()
    ) as mock_update:
        res = await client.put(PATH, headers=HDR, json={"org_id": 1, "plan": "pro"})

    assert res.status_code == 200
    assert res.json()["plan"] == "pro"
    written_config = mock_update.call_args.args[1]
    assert written_config["cloud"]["plan"] == "pro"


async def test_update_plan_invalidates_caches(client, db):
    # A plan change must proactively clear the config, org-by-slug and usage
    # caches so the new plan/limits are reflected immediately (not after TTL).
    await _add_org(db, config={"config_version": "1.0"})
    with patch(
        "src.services.plans.apply.update_org_with_config_no_auth", new=AsyncMock()
    ), patch("src.services.plans.apply.invalidate_org_config_cache") as m_cfg, patch(
        "src.services.plans.apply.invalidate_org_cache"
    ) as m_slug, patch(
        "src.services.plans.apply.invalidate_usage_cache"
    ) as m_usage:
        res = await client.put(PATH, headers=HDR, json={"org_id": 1, "plan": "pro"})

    assert res.status_code == 200
    m_cfg.assert_called_once_with(1)
    m_usage.assert_called_once_with(1)
    m_slug.assert_called_once()


async def test_update_plan_v2_sets_top_level_plan(client, db):
    await _add_org(db, config={"config_version": "2.0"})
    with patch(
        "src.services.plans.apply.update_org_with_config_no_auth", new=AsyncMock()
    ) as mock_update:
        res = await client.put(PATH, headers=HDR, json={"org_id": 1, "plan": "standard"})

    assert res.status_code == 200
    written_config = mock_update.call_args.args[1]
    assert written_config["plan"] == "standard"


async def test_plan_paid_through_an_ee_integration_is_left_alone(client, db):
    # EE's AWS Marketplace integration owns the plan of an org AWS bills, so
    # Stripe billing calling this endpoint must not move it.
    await _add_org(db, config={"config_version": "2.0"})
    aws = type("AwsModule", (), {"aws_managed_plan": AsyncMock(return_value="pro")})
    with patch("src.routers.orgs.org_plan.get_ee_module", return_value=aws), patch(
        "src.services.plans.apply.update_org_with_config_no_auth", new=AsyncMock()
    ) as mock_update:
        res = await client.put(PATH, headers=HDR, json={"org_id": 1, "plan": "free"})

    assert res.status_code == 200
    assert res.json()["plan"] == "pro"
    assert res.json()["managed_by"] == "aws_marketplace"
    mock_update.assert_not_awaited()


async def test_plan_not_paid_through_an_ee_integration_is_updated(client, db):
    await _add_org(db, config={"config_version": "2.0"})
    aws = type("AwsModule", (), {"aws_managed_plan": AsyncMock(return_value=None)})
    with patch("src.routers.orgs.org_plan.get_ee_module", return_value=aws), patch(
        "src.services.plans.apply.update_org_with_config_no_auth", new=AsyncMock()
    ) as mock_update:
        res = await client.put(PATH, headers=HDR, json={"org_id": 1, "plan": "standard"})

    assert res.status_code == 200
    assert res.json()["managed_by"] is None
    mock_update.assert_awaited_once()


async def test_invalid_key_is_forbidden(client, db):
    await _add_org(db)
    res = await client.put(
        PATH, headers={"X-Internal-Key": "wrong"}, json={"org_id": 1, "plan": "pro"}
    )
    assert res.status_code == 403


async def test_missing_key_is_unprocessable(client, db):
    res = await client.put(PATH, json={"org_id": 1, "plan": "pro"})
    assert res.status_code == 422


async def test_invalid_plan_is_rejected(client, db):
    await _add_org(db)
    res = await client.put(PATH, headers=HDR, json={"org_id": 1, "plan": "gold"})
    assert res.status_code == 422


async def test_org_not_found(client, db):
    res = await client.put(PATH, headers=HDR, json={"org_id": 999, "plan": "pro"})
    assert res.status_code == 404


async def test_org_config_not_found(client, db):
    await _add_org(db, with_config=False)
    res = await client.put(PATH, headers=HDR, json={"org_id": 1, "plan": "pro"})
    assert res.status_code == 404
