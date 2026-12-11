"""AWS Marketplace fulfillment: src/routers/orgs/aws_marketplace.py and
src/services/aws_marketplace/service.py. AWS is stubbed at the two boto3
calls; everything else (rows, plan writes, the Stripe skip) runs for real."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlmodel import select

from src.core.events.database import get_db_session
from src.db.aws_marketplace import AwsMarketplaceStatus, AwsMarketplaceSubscription
from src.db.organization_config import OrganizationConfig
from src.db.organizations import Organization
from src.routers.orgs.aws_marketplace import router
from src.routers.orgs.org_plan import internal_router
from src.services.aws_marketplace import service

KEY = "test-internal-key"
HDR = {"X-Internal-Key": KEY}
BASE = "/api/v1/cloud_internal/aws_marketplace"
PRODUCT = "prod-abc123"
ACCOUNT = "111122223333"
ARN = "arn:aws:license-manager::111122223333:license:l-0123456789abcdef"
FUTURE = datetime.now(timezone.utc) + timedelta(days=30)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("CLOUD_INTERNAL_KEY", KEY)
    monkeypatch.setenv("AWS_MARKETPLACE_PRODUCT_CODE", PRODUCT)


@pytest.fixture
def app(db):
    app = FastAPI()
    app.include_router(internal_router, prefix="/api/v1/cloud_internal")
    app.include_router(router, prefix=BASE)
    app.dependency_overrides[get_db_session] = lambda: db
    yield app
    app.dependency_overrides.clear()


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def plan_write():
    """The org config write and its caches; the plan endpoint's own tests cover them."""
    with patch(
        "src.services.plans.apply.update_org_with_config_no_auth", new=AsyncMock()
    ) as write, patch("src.services.plans.apply.invalidate_org_config_cache"), patch(
        "src.services.plans.apply.invalidate_org_cache"
    ), patch("src.services.plans.apply.invalidate_usage_cache"):
        yield write


def resolved(**overrides):
    data = {
        "CustomerIdentifier": "cust-1",
        "CustomerAWSAccountId": ACCOUNT,
        "ProductCode": PRODUCT,
        "LicenseArn": ARN,
    }
    data.update(overrides)
    return data


def ent(dimension="pro", **overrides):
    data = {
        "ProductCode": PRODUCT,
        "Dimension": dimension,
        "CustomerAWSAccountId": ACCOUNT,
        "LicenseArn": ARN,
        "Value": {"IntegerValue": 1},
        "ExpirationDate": FUTURE,
    }
    data.update(overrides)
    return data


def aws(resolve=None, entitlements=None):
    """Stub both AWS calls. Either may be a value or an exception."""
    def _resolve(token):
        if isinstance(resolve, Exception):
            raise resolve
        return resolve if resolve is not None else resolved()

    def _entitlements(product_code, account_id):
        if isinstance(entitlements, Exception):
            raise entitlements
        return entitlements if entitlements is not None else [ent()]

    return patch.object(service, "_resolve_customer_sync", side_effect=_resolve), patch.object(
        service, "_get_entitlements_sync", side_effect=_entitlements
    )


def client_error(code):
    return ClientError({"Error": {"Code": code, "Message": "x"}}, "Op")


async def add_org(db, org_id=1, is_demo=False):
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
            is_demo=is_demo,
        )
    )
    db.add(OrganizationConfig(org_id=org_id, config={"config_version": "2.0", "plan": "free"}))
    await db.commit()


async def resolve(client, token="tok"):
    r, e = aws()
    with r, e:
        res = await client.post(f"{BASE}/resolve", json={"registration_token": token}, headers=HDR)
    assert res.status_code == 200, res.text
    return res.json()


async def row_for(db, **where):
    query = select(AwsMarketplaceSubscription)
    for key, value in where.items():
        query = query.where(getattr(AwsMarketplaceSubscription, key) == value)
    return (await db.execute(query)).scalars().first()


# ---------------------------------------------------------------------------
# resolve
# ---------------------------------------------------------------------------


async def test_requires_internal_key(client):
    res = await client.post(f"{BASE}/resolve", json={"registration_token": "t"}, headers={"X-Internal-Key": "nope"})
    assert res.status_code == 403


async def test_resolve_records_a_pending_buyer(client, db):
    body = await resolve(client)
    assert body["status"] == AwsMarketplaceStatus.PENDING
    assert body["account_hint"] == "3333"
    assert len(body["registration_id"]) >= 32
    row = await row_for(db, license_arn=ARN)
    assert row.customer_aws_account_id == ACCOUNT
    assert row.product_code == PRODUCT
    assert row.org_id is None


async def test_resolving_again_rotates_the_handle(client, db):
    first = await resolve(client)
    second = await resolve(client)
    assert first["registration_id"] != second["registration_id"]
    rows = (await db.execute(select(AwsMarketplaceSubscription))).scalars().all()
    assert len(rows) == 1


async def test_resolve_without_license_matches_on_account(client, db):
    r, e = aws(resolve=resolved(LicenseArn=None))
    with r, e:
        a = await client.post(f"{BASE}/resolve", json={"registration_token": "t"}, headers=HDR)
        b = await client.post(f"{BASE}/resolve", json={"registration_token": "t"}, headers=HDR)
    assert a.status_code == b.status_code == 200
    rows = (await db.execute(select(AwsMarketplaceSubscription))).scalars().all()
    assert len(rows) == 1 and rows[0].license_arn is None


@pytest.mark.parametrize("code", ["InvalidTokenException", "ExpiredTokenException"])
async def test_resolve_rejects_a_bad_token(client, code):
    r, e = aws(resolve=client_error(code))
    with r, e:
        res = await client.post(f"{BASE}/resolve", json={"registration_token": "t"}, headers=HDR)
    assert res.status_code == 400
    assert "no longer valid" in res.json()["detail"]


async def test_resolve_reports_aws_outage(client):
    r, e = aws(resolve=client_error("ThrottlingException"))
    with r, e:
        res = await client.post(f"{BASE}/resolve", json={"registration_token": "t"}, headers=HDR)
    assert res.status_code == 502


async def test_resolve_refuses_another_product(client):
    r, e = aws(resolve=resolved(ProductCode="prod-other"))
    with r, e:
        res = await client.post(f"{BASE}/resolve", json={"registration_token": "t"}, headers=HDR)
    assert res.status_code == 400


async def test_resolve_requires_an_account(client):
    r, e = aws(resolve=resolved(CustomerAWSAccountId=""))
    with r, e:
        res = await client.post(f"{BASE}/resolve", json={"registration_token": "t"}, headers=HDR)
    assert res.status_code == 502


async def test_resolve_rejects_a_blank_token(db):
    with pytest.raises(Exception) as exc:
        await service.resolve_registration(db, "  ")
    assert getattr(exc.value, "status_code", None) == 400


# ---------------------------------------------------------------------------
# registration + link
# ---------------------------------------------------------------------------


async def test_registration_is_readable_until_it_expires(client, db):
    body = await resolve(client)
    rid = body["registration_id"]
    res = await client.get(f"{BASE}/registrations/{rid}", headers=HDR)
    assert res.status_code == 200 and res.json()["status"] == "pending"

    row = await row_for(db, registration_id=rid)
    row.registration_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.add(row)
    await db.commit()
    assert (await client.get(f"{BASE}/registrations/{rid}", headers=HDR)).status_code == 404
    assert (await client.get(f"{BASE}/registrations/unknown", headers=HDR)).status_code == 404


async def test_link_puts_the_org_on_the_entitled_plan(client, db, plan_write):
    await add_org(db)
    rid = (await resolve(client))["registration_id"]
    r, e = aws(entitlements=[ent("standard"), ent("business"), ent("pro")])
    with r, e:
        res = await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1, "user_id": 7}, headers=HDR)
    assert res.status_code == 200, res.text
    assert res.json()["plan"] == "business" and res.json()["status"] == "active"
    plan_write.assert_awaited_once()
    assert plan_write.await_args.args[1]["plan"] == "business"
    row = await row_for(db, license_arn=ARN)
    assert (row.org_id, row.linked_by_user_id, row.dimension) == (1, 7, "business")

    # From now on Stripe billing leaves the org alone.
    res = await client.put(
        "/api/v1/cloud_internal/update_org_plan", json={"org_id": 1, "plan": "free"}, headers=HDR
    )
    assert res.json()["managed_by"] == "aws_marketplace"
    assert res.json()["plan"] == "business"
    assert plan_write.await_count == 1

    res = await client.get(f"{BASE}/orgs/1", headers=HDR)
    assert res.json()["managed"] is True and res.json()["plan"] == "business"


async def test_link_waits_for_the_entitlement(client, db, plan_write):
    await add_org(db)
    rid = (await resolve(client))["registration_id"]
    r, e = aws(entitlements=[])
    with r, e:
        res = await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)
    assert res.status_code == 409
    assert "not confirmed" in res.json()["detail"]
    plan_write.assert_not_awaited()


async def test_link_reports_aws_outage(client, db, plan_write):
    await add_org(db)
    rid = (await resolve(client))["registration_id"]
    r, e = aws(entitlements=client_error("ThrottlingException"))
    with r, e:
        res = await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)
    assert res.status_code == 502


async def test_link_refuses_the_demo(client, db, plan_write):
    await add_org(db, is_demo=True)
    rid = (await resolve(client))["registration_id"]
    r, e = aws()
    with r, e:
        res = await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)
    assert res.status_code == 403
    assert (await row_for(db, license_arn=ARN)).org_id is None


async def test_a_license_pays_for_one_org(client, db, plan_write):
    await add_org(db, 1)
    await add_org(db, 2)
    rid = (await resolve(client))["registration_id"]
    r, e = aws()
    with r, e:
        assert (await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)).status_code == 200
        res = await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 2}, headers=HDR)
        assert res.status_code == 409 and "another organization" in res.json()["detail"]
        # Linking the same org again is fine (a buyer coming back).
        assert (await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)).status_code == 200


async def test_an_org_is_paid_by_one_license(client, db, plan_write):
    await add_org(db)
    first = (await resolve(client))["registration_id"]
    other_arn = ARN.replace("0123456789abcdef", "fedcba9876543210")
    r, e = aws()
    with r, e:
        assert (await client.post(f"{BASE}/link", json={"registration_id": first, "org_id": 1}, headers=HDR)).status_code == 200
    r, e = aws(resolve=resolved(LicenseArn=other_arn), entitlements=[ent(LicenseArn=other_arn)])
    with r, e:
        second = (await client.post(f"{BASE}/resolve", json={"registration_token": "t2"}, headers=HDR)).json()["registration_id"]
        res = await client.post(f"{BASE}/link", json={"registration_id": second, "org_id": 1}, headers=HDR)
    assert res.status_code == 409 and "another AWS subscription" in res.json()["detail"]


def racing(db, competing):
    """Run `competing` (a write by another request) while the link waits on AWS."""
    real = service._fetch_entitlement

    async def fetch(row):
        await competing()
        return await real(row)

    return patch.object(service, "_fetch_entitlement", side_effect=fetch)


async def test_a_racing_link_to_another_org_loses(client, db, plan_write):
    await add_org(db, 1)
    await add_org(db, 2)
    rid = (await resolve(client))["registration_id"]

    async def other_org_wins():
        row = await row_for(db, registration_id=rid)
        row.org_id, row.status = 2, AwsMarketplaceStatus.ACTIVE
        db.add(row)
        await db.commit()

    r, e = aws()
    with r, e, racing(db, other_org_wins):
        res = await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)
    assert res.status_code == 409 and "another organization" in res.json()["detail"]
    plan_write.assert_not_awaited()
    assert (await row_for(db, registration_id=rid)).org_id == 2


async def test_a_racing_license_for_the_same_org_loses(client, db, plan_write):
    await add_org(db)
    first = (await resolve(client))["registration_id"]
    other_arn = ARN.replace("0123456789abcdef", "fedcba9876543210")
    r, e = aws(resolve=resolved(LicenseArn=other_arn), entitlements=[ent(LicenseArn=other_arn)])
    with r, e:
        second = (await client.post(f"{BASE}/resolve", json={"registration_token": "t2"}, headers=HDR)).json()["registration_id"]

    async def second_license_wins():
        row = await row_for(db, registration_id=second)
        row.org_id, row.status = 1, AwsMarketplaceStatus.ACTIVE
        db.add(row)
        await db.commit()

    r, e = aws()
    with r, e, racing(db, second_license_wins):
        res = await client.post(f"{BASE}/link", json={"registration_id": first, "org_id": 1}, headers=HDR)
    assert res.status_code == 409 and "another AWS subscription" in res.json()["detail"]
    plan_write.assert_not_awaited()
    row = await row_for(db, registration_id=first)
    assert (row.org_id, row.status) == (None, AwsMarketplaceStatus.PENDING)


async def test_org_billing_for_an_org_without_aws(client):
    assert (await client.get(f"{BASE}/orgs/5", headers=HDR)).json() == {"managed": False}


# ---------------------------------------------------------------------------
# events + refresh
# ---------------------------------------------------------------------------


async def linked(client, db, dimension="pro"):
    await add_org(db)
    rid = (await resolve(client))["registration_id"]
    r, e = aws(entitlements=[ent(dimension)])
    with r, e:
        res = await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)
    assert res.status_code == 200
    return rid


def license_event(arn=ARN):
    return {
        "detail-type": "License Updated - Manufacturer",
        "detail": {"license": {"licenseArn": arn}, "product": {"code": PRODUCT}},
    }


async def test_event_moves_the_plan(client, db, plan_write):
    await linked(client, db, "pro")
    r, e = aws(entitlements=[ent("business")])
    with r, e:
        res = await client.post(f"{BASE}/events", json=license_event(), headers=HDR)
    assert res.json() == {"matched": 1, "results": {"updated": 1}}
    assert plan_write.await_args.args[1]["plan"] == "business"
    assert (await row_for(db, license_arn=ARN)).plan == "business"


async def test_event_ends_the_subscription_then_renewal_restores_it(client, db, plan_write):
    await linked(client, db, "pro")
    expired = ent("pro", ExpirationDate=datetime.now(timezone.utc) - timedelta(days=1))
    r, e = aws(entitlements=[expired])
    with r, e:
        res = await client.post(f"{BASE}/events", json=license_event(), headers=HDR)
    assert res.json()["results"] == {"ended": 1}
    assert plan_write.await_args.args[1]["plan"] == "free"
    row = await row_for(db, license_arn=ARN)
    assert row.status == AwsMarketplaceStatus.ENDED
    assert (await client.get(f"{BASE}/orgs/1", headers=HDR)).json() == {"managed": False}

    # Ended stays ended while nothing changes.
    r, e = aws(entitlements=[])
    with r, e:
        res = await client.post(f"{BASE}/events", json=license_event(), headers=HDR)
    assert res.json()["results"] == {"unchanged": 1}

    r, e = aws(entitlements=[ent("standard")])
    with r, e:
        res = await client.post(f"{BASE}/events", json=license_event(), headers=HDR)
    assert res.json()["results"] == {"renewed": 1}
    assert plan_write.await_args.args[1]["plan"] == "standard"
    assert (await row_for(db, license_arn=ARN)).status == AwsMarketplaceStatus.ACTIVE


async def test_an_old_license_coming_back_does_not_displace_the_new_one(client, db, plan_write):
    await linked(client, db, "pro")
    expired = ent("pro", ExpirationDate=datetime.now(timezone.utc) - timedelta(days=1))
    r, e = aws(entitlements=[expired])
    with r, e:
        await client.post(f"{BASE}/events", json=license_event(), headers=HDR)

    # The buyer subscribes again on a new license and attaches the same org.
    other_arn = ARN.replace("0123456789abcdef", "fedcba9876543210")
    r, e = aws(resolve=resolved(LicenseArn=other_arn), entitlements=[ent("business", LicenseArn=other_arn)])
    with r, e:
        rid = (await client.post(f"{BASE}/resolve", json={"registration_token": "t2"}, headers=HDR)).json()["registration_id"]
        assert (await client.post(f"{BASE}/link", json={"registration_id": rid, "org_id": 1}, headers=HDR)).status_code == 200

    # AWS then reports the old license as entitled again: the new one still decides.
    plan_write.reset_mock()
    r, e = aws(entitlements=[ent("standard")])
    with r, e:
        res = await client.post(f"{BASE}/events", json=license_event(), headers=HDR)
    assert res.json()["results"] == {"superseded": 1}
    plan_write.assert_not_awaited()
    assert (await row_for(db, license_arn=ARN)).status == AwsMarketplaceStatus.ENDED
    assert (await row_for(db, license_arn=other_arn)).status == AwsMarketplaceStatus.ACTIVE


async def test_event_for_a_buyer_who_has_not_picked_an_org(client, db, plan_write):
    await resolve(client)
    r, e = aws(entitlements=[ent("standard")])
    with r, e:
        res = await client.post(f"{BASE}/events", json=license_event(), headers=HDR)
    assert res.json()["results"] == {"updated": 1}
    plan_write.assert_not_awaited()
    row = await row_for(db, license_arn=ARN)
    assert (row.status, row.plan) == (AwsMarketplaceStatus.PENDING, "standard")

    r, e = aws(entitlements=[])
    with r, e:
        res = await client.post(f"{BASE}/events", json=license_event(), headers=HDR)
    assert res.json()["results"] == {"unchanged": 1}
    assert (await row_for(db, license_arn=ARN)).status == AwsMarketplaceStatus.PENDING


async def test_event_falls_back_to_the_buyer_account(client, db, plan_write):
    await linked(client, db)
    event = {"detail-type": "Purchase Agreement Created - Manufacturer", "detail": {"acceptor": {"accountId": ACCOUNT}}}
    r, e = aws(entitlements=[ent("pro")])
    with r, e:
        res = await client.post(f"{BASE}/events", json=event, headers=HDR)
    assert res.json()["matched"] == 1


async def test_event_for_an_unknown_license_does_nothing(client, db, plan_write):
    other = ARN.replace("0123456789abcdef", "0000000000000000")
    res = await client.post(f"{BASE}/events", json=license_event(other), headers=HDR)
    assert res.json() == {"matched": 0, "results": {}}
    res = await client.post(f"{BASE}/events", json={"detail": None}, headers=HDR)
    assert res.json() == {"matched": 0, "results": {}}


async def test_refresh_rechecks_attached_subscriptions(client, db, plan_write):
    await linked(client, db)
    r, e = aws(entitlements=[ent("pro")])
    with r, e:
        res = await client.post(f"{BASE}/refresh", headers=HDR)
    assert res.json() == {"checked": 1, "results": {"updated": 1}, "errors": 0}

    r, e = aws(entitlements=client_error("ThrottlingException"))
    with r, e:
        res = await client.post(f"{BASE}/refresh", headers=HDR)
    assert res.json() == {"checked": 1, "results": {}, "errors": 1}


# ---------------------------------------------------------------------------
# pieces
# ---------------------------------------------------------------------------


def test_best_entitlement_skips_what_does_not_grant_a_plan():
    now = datetime.now(timezone.utc)
    other = ARN.replace("0123456789abcdef", "1111111111111111")
    assert service.best_entitlement(
        [
            ent("enterprise", ExpirationDate=now - timedelta(seconds=1)),
            ent("business", Value={"IntegerValue": 0}),
            ent("business", Value={"BooleanValue": False}),
            ent("enterprise", LicenseArn=other),
            ent("unknown-dimension"),
        ],
        ARN,
        now,
    ) is None
    best = service.best_entitlement(
        [ent("standard", Value={"BooleanValue": True}), ent("pro", Value={}, ExpirationDate=None)],
        ARN,
    )
    assert best["Dimension"] == "pro"
    # Naive datetimes (as some SDK paths return) count as UTC.
    naive = (now + timedelta(days=1)).replace(tzinfo=None)
    assert service.best_entitlement([ent("Standard", ExpirationDate=naive)], None)["Dimension"] == "Standard"


def test_event_targets_reads_arns_and_acceptor():
    arns, accounts = service.event_targets(
        {"a": [{"licenseArn": ARN}], "acceptor": {"accountId": ACCOUNT}, "proposer": {"accountId": "x"}}
    )
    assert arns == {ARN} and accounts == {ACCOUNT}


def test_client_uses_dedicated_credentials(monkeypatch):
    fake = MagicMock()
    with patch("boto3.client", fake):
        monkeypatch.delenv("AWS_MARKETPLACE_ACCESS_KEY_ID", raising=False)
        service._client("meteringmarketplace")
        assert "aws_access_key_id" not in fake.call_args.kwargs
        monkeypatch.setenv("AWS_MARKETPLACE_ACCESS_KEY_ID", "AKIA")
        monkeypatch.setenv("AWS_MARKETPLACE_SECRET_ACCESS_KEY", "secret")
        service._client("marketplace-entitlement")
    assert fake.call_args.kwargs == {
        "region_name": "us-east-1",
        "aws_access_key_id": "AKIA",
        "aws_secret_access_key": "secret",
    }


def test_aws_calls_go_through_boto3():
    client = MagicMock()
    client.resolve_customer.return_value = {"ProductCode": PRODUCT}
    client.get_entitlements.side_effect = [
        {"Entitlements": [ent("pro")], "NextToken": "n"},
        {"Entitlements": [ent("business")]},
    ]
    with patch.object(service, "_client", return_value=client):
        assert service._resolve_customer_sync("tok") == {"ProductCode": PRODUCT}
        assert [x["Dimension"] for x in service._get_entitlements_sync(PRODUCT, ACCOUNT)] == ["pro", "business"]
    assert client.get_entitlements.call_args_list[1].kwargs["NextToken"] == "n"
    assert client.get_entitlements.call_args_list[0].kwargs["Filter"] == {"CUSTOMER_AWS_ACCOUNT_ID": [ACCOUNT]}


def test_new_rows_are_stamped_in_utc():
    row = AwsMarketplaceSubscription(
        registration_id="reg-stamp",
        registration_expires_at=datetime.now(timezone.utc),
        product_code=PRODUCT,
        customer_aws_account_id=ACCOUNT,
    )
    assert row.status == AwsMarketplaceStatus.PENDING
    assert row.created_at.tzinfo is timezone.utc
    assert row.updated_at.tzinfo is timezone.utc
