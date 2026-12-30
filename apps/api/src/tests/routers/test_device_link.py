"""Signing a television in from a phone: src/routers/device_link.py and
src/services/auth/device_link.py."""

import asyncio
import json
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import fakeredis
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.core.events.database import get_db_session
from src.db.organization_config import OrganizationConfig
from src.db.users import AnonymousUser, APITokenUser, PublicUser, User
from src.routers.device_link import router
from src.security.auth import (
    create_access_token,
    create_refresh_token,
    decode_jwt,
    decode_refresh_token,
    get_authenticated_user,
    get_current_user,
)
from src.security.session_context import (
    AMR_CLAIM,
    CUSTOM_DOMAIN_CLAIM,
    SORG_CLAIM,
    SessionProvenance,
    set_session_provenance,
)
from src.services.auth import device_link
from src.services.auth.device_link import digest
from src.services.auth.session import create_mfa_pending_token
from src.services.orgs.auth_policy import METHOD_NOT_ALLOWED_CODE, evaluate_org_auth
from src.services.security.rate_limiting import check_rate_limit

BASE = "/api/v1/auth/devices"


@pytest.fixture
def store():
    fake = fakeredis.FakeRedis()
    with patch("src.services.auth.device_link.get_redis_client", return_value=fake):
        yield fake


@pytest.fixture(autouse=True)
def limits():
    with (
        patch("src.routers.device_link.check_rate_limit", return_value=(True, 1, 600)) as general,
        patch("src.routers.device_link.check_login_rate_limit", return_value=(True, 0)) as login,
        patch("src.services.auth.device_link._is_token_revoked_for_user", return_value=False) as revoked,
        patch("src.routers.device_link.track_login", new=AsyncMock()) as tracked,
    ):
        yield {"general": general, "login": login, "revoked": revoked, "tracked": tracked}
    set_session_provenance(None)


@pytest.fixture
async def person(db):
    user = User(
        id=31,
        username="tv",
        first_name="Tess",
        last_name="Vision",
        email="tv@test.com",
        password="hashed_password",
        user_uuid="user_tv",
        email_verified=True,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@pytest.fixture
def app(db, store):
    app = FastAPI()
    app.include_router(router, prefix=BASE)
    app.dependency_overrides[get_db_session] = lambda: db
    return app


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def signed_in(app, user, **provenance):
    async def who():
        set_session_provenance(SessionProvenance(**provenance) if provenance else None)
        return user

    app.dependency_overrides[get_authenticated_user] = who


class Screen:
    """A television."""

    def __init__(self, client):
        self.client = client
        self.verifier = secrets.token_urlsafe(32)

    async def start(self, name="Living room"):
        r = await self.client.post(
            f"{BASE}/start", json={"challenge": digest(self.verifier), "name": name, "kind": "apple_tv"}
        )
        assert r.status_code == 200, r.text
        self.code, self.secret = r.json()["code"], r.json()["secret"]
        return r.json()

    async def poll(self, secret=None):
        return await self.client.post(f"{BASE}/{self.code}/poll", json={"secret": secret or self.secret})

    async def redeem(self, grant, verifier=None):
        return await self.client.post(f"{BASE}/token", json={"grant": grant, "verifier": verifier or self.verifier})


async def approve(client, challenge):
    r = await client.post(f"{BASE}/approve", json={"challenge": challenge})
    assert r.status_code == 200, r.text
    return r.json()["grant"]


async def test_a_phone_lets_a_television_in(app, client, person, limits, store):
    screen = Screen(client)
    shown = await screen.start()
    assert shown["expires_in"] == 600 and shown["interval"] == 3
    assert (await screen.poll()).json()["status"] == "waiting"

    # The phone reads the code off the screen, however it was typed.
    typed = f" {screen.code[:4].lower()}-{screen.code[4:]} "
    seen = (await client.get(f"{BASE}/{typed}")).json()
    assert seen == {"challenge": digest(screen.verifier), "name": "Living room", "kind": "apple_tv"}

    signed_in(app, PublicUser.model_validate(person), amr="google", org_id=7, custom_domain=True)
    grant = await approve(client, seen["challenge"])
    # The pass goes through the meeting point: nothing in it names the person.
    assert "tv@test.com" not in json.dumps(decode_jwt(grant)) and "Tess" not in json.dumps(decode_jwt(grant))

    left = {"server": "https://learn.example.com", "org": "bright", "grant": grant}
    assert (await client.post(f"{BASE}/{typed}/answer", json=left)).status_code == 204
    ready = (await screen.poll()).json()
    assert ready == {"status": "ready", **left}

    r = await screen.redeem(ready["grant"])
    assert r.status_code == 200, r.text
    assert r.json()["user"]["email"] == "tv@test.com"
    assert "set-cookie" not in r.headers
    session = decode_jwt(r.json()["tokens"]["access_token"])
    assert (session["sub"], session["purpose"], session["type"]) == ("tv@test.com", "session", "access")
    # The organization's sign-in rules see the same sign-in the phone made.
    assert (session[AMR_CLAIM], session[SORG_CLAIM], session[CUSTOM_DOMAIN_CLAIM]) == ("google", 7, True)
    assert decode_refresh_token(r.json()["tokens"]["refresh_token"])["sub"] == "tv@test.com"
    limits["tracked"].assert_awaited_once_with(31, "google", 7)

    assert (await screen.redeem(ready["grant"])).status_code == 410, "a pass works once"
    # Nothing about a waiting device outlives its code.
    assert store.keys() and all(0 < store.ttl(k) <= 600 for k in store.keys())


async def test_a_pass_needs_the_verifier_of_its_own_device(app, client, person):
    screen, other = Screen(client), Screen(client)
    signed_in(app, PublicUser.model_validate(person))
    grant = await approve(client, digest(screen.verifier))
    assert (await other.redeem(grant)).status_code == 410
    # And a wrong try does not spend it.
    assert (await screen.redeem(grant)).status_code == 200


async def test_a_session_or_another_link_is_not_a_pass(client, person):
    screen = Screen(client)
    claims = {"sub": person.user_uuid, "chl": digest(screen.verifier), "jti": "one"}
    for data in ({**claims, "purpose": "session"}, {**claims, "purpose": "magic_login"}, {"sub": "x", "purpose": "device_link"}):
        assert (await screen.redeem(create_access_token(data=data))).status_code == 410
    assert (await screen.redeem("nonsense")).status_code == 410


async def test_a_pass_is_not_a_session(client, person):
    grant = device_link.make_grant(person.user_uuid, "c" * 43).grant
    assert decode_jwt(grant)["purpose"] == "device_link"


async def test_signing_out_or_a_new_password_ends_a_pass(app, client, db, person, limits):
    signed_in(app, PublicUser.model_validate(person))
    screen = Screen(client)
    grant = await approve(client, digest(screen.verifier))
    limits["revoked"].return_value = True
    assert (await screen.redeem(grant)).status_code == 410
    limits["revoked"].return_value = False

    later = datetime.now(timezone.utc) + timedelta(minutes=1)
    for changed in (later, later.replace(tzinfo=None)):
        grant = await approve(client, digest(screen.verifier))
        person.password_changed_at = changed
        assert device_link._stale(person, decode_jwt(grant))
    person.password_changed_at = datetime.now(timezone.utc) - timedelta(days=1)
    assert not device_link._stale(person, decode_jwt(grant))


async def test_a_deleted_account_cannot_be_opened(client):
    screen = Screen(client)
    grant = device_link.make_grant("user_gone", digest(screen.verifier)).grant
    assert (await screen.redeem(grant)).status_code == 410


async def test_only_a_person_signed_in_can_approve(app, client, person):
    body = {"challenge": "c" * 43}
    with patch("src.security.auth.get_current_user", new=AsyncMock(return_value=AnonymousUser())):
        assert (await client.post(f"{BASE}/approve", json=body)).status_code == 401
    signed_in(app, APITokenUser(id=4, user_uuid="apitoken_4", username="api_token", org_id=1, token_name="t", created_by_user_id=1))
    assert (await client.post(f"{BASE}/approve", json=body)).status_code == 403
    for method in ("lti", "embed", "impersonation"):
        signed_in(app, PublicUser.model_validate(person), amr=method, org_id=1)
        assert (await client.post(f"{BASE}/approve", json=body)).status_code == 403


async def test_a_half_finished_or_refresh_token_cannot_approve(client, person):
    # The real check, not the stand-in: two-step sign-in has to be complete.
    for token in (
        create_mfa_pending_token("tv@test.com", "password"),
        create_refresh_token({"sub": "tv@test.com", "purpose": "session"}),
        device_link.make_grant(person.user_uuid, "c" * 43).grant,
    ):
        r = await client.post(
            f"{BASE}/approve", json={"challenge": "c" * 43}, headers={"Authorization": f"Bearer {token}"}
        )
        assert r.status_code == 401, r.text


async def test_an_organization_that_requires_sso_requires_it_on_the_television(app, client, db, org, person):
    db.add(
        OrganizationConfig(
            org_id=org.id,
            config={"config_version": "2.0", "admin_toggles": {"security": {"allowed_auth_methods": ["sso"]}}},
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
    )
    await db.commit()
    person_id = person.id
    for method, refused in (("password", METHOD_NOT_ALLOWED_CODE), ("sso", None)):
        phone = create_access_token({"sub": "tv@test.com", "purpose": "session", "amr": method, "sorg": org.id})
        screen = Screen(client)
        r = await client.post(
            f"{BASE}/approve",
            json={"challenge": digest(screen.verifier)},
            headers={"Authorization": f"Bearer {phone}"},
        )
        tokens = (await screen.redeem(r.json()["grant"])).json()["tokens"]
        # The session the television got, read the way every other route reads it.
        request = SimpleNamespace(
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
            cookies={},
            path_params={},
            query_params={},
            scope={"path": "/", "method": "GET"},
            state=SimpleNamespace(),
        )
        assert (await get_current_user(request, db)).id == person_id
        db._auth_policy_cache = {}
        block = await evaluate_org_auth(db, person_id, org.id)
        assert (block or {}).get("code") == refused


async def test_only_the_device_hears_its_answer(client):
    screen = Screen(client)
    await screen.start()
    assert (await screen.poll(secret="someone-else")).status_code == 404


async def test_the_first_answer_stands(client, store):
    screen = Screen(client)
    await screen.start()
    mine = {"server": "https://a.example.com", "grant": "first"}
    assert (await client.post(f"{BASE}/{screen.code}/answer", json=mine)).status_code == 204
    # A phone that never heard back asks again.
    assert (await client.post(f"{BASE}/{screen.code}/answer", json=mine)).status_code == 204
    r = await client.post(f"{BASE}/{screen.code}/answer", json={**mine, "grant": "second"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "DEVICE_ALREADY_CONNECTED"
    assert (await screen.poll()).json()["grant"] == "first"
    # For as long as the code lives, even once the pass itself has run out.
    key = device_link._key(screen.code)
    assert device_link.GRANT_TTL.total_seconds() < store.ttl(f"{key}:answer") <= store.ttl(key)


async def test_a_code_and_a_pass_run_out(app, client, person, store):
    screen = Screen(client)
    await screen.start()
    signed_in(app, PublicUser.model_validate(person))
    with patch("src.services.auth.device_link.GRANT_TTL", timedelta(seconds=-1)):
        late = await approve(client, digest(screen.verifier))
    r = await screen.redeem(late)
    assert r.status_code == 410 and r.json()["detail"]["code"] == "DEVICE_GRANT_INVALID"

    key = device_link._key(screen.code)
    assert 0 < store.ttl(key) <= 600
    store.pexpire(key, 1)
    await asyncio.sleep(0.01)
    assert (await client.get(f"{BASE}/{screen.code}")).status_code == 404
    assert (await screen.poll()).status_code == 404


async def test_an_old_code_is_unknown_everywhere(client):
    answer = {"server": "https://a.example.com", "grant": "g"}
    for r in (
        await client.get(f"{BASE}/BCDF2345"),
        await client.post(f"{BASE}/BCDF2345/poll", json={"secret": "s"}),
        await client.post(f"{BASE}/BCDF2345/answer", json=answer),
    ):
        assert r.status_code == 404 and r.json()["detail"]["code"] == "DEVICE_CODE_UNKNOWN"


@pytest.mark.parametrize(
    "server", ["ftp://a.example.com", "learn.example.com", "https://", "https://me@a.example.com", "http://[bad"]
)
async def test_an_answer_names_a_web_address(client, server):
    screen = Screen(client)
    await screen.start()
    r = await client.post(f"{BASE}/{screen.code}/answer", json={"server": server, "grant": "g"})
    assert r.status_code == 422


async def test_a_challenge_is_a_digest(client):
    r = await client.post(f"{BASE}/start", json={"challenge": "short"})
    assert r.status_code == 422


async def test_a_long_name_is_shortened_not_refused(client):
    # Eleven letters to the TV that counts them, seventy-seven code points here.
    screen = Screen(client)
    await screen.start(name=" " + "👨‍👩‍👧‍👦" * 11)
    name = (await client.get(f"{BASE}/{screen.code}")).json()["name"]
    assert name.startswith("👨‍👩‍👧‍👦") and len(name) == 60
    r = await client.post(f"{BASE}/start", json={"challenge": "c" * 43, "name": 7})
    assert r.status_code == 422


async def test_two_screens_never_share_a_code(client):
    with patch("src.services.auth.device_link.secrets.choice", return_value="B"):
        assert (await Screen(client).start())["code"] == "BBBBBBBB"
        r = await client.post(f"{BASE}/start", json={"challenge": "c" * 43})
        assert r.status_code == 503


async def test_without_redis_it_is_not_offered(app, client, person):
    signed_in(app, PublicUser.model_validate(person))
    challenge, answer = {"challenge": "c" * 43}, {"server": "https://a.example.com", "grant": "g"}
    # The real counter, which has a plainer answer of its own when there is no Redis.
    with (
        patch("src.services.auth.device_link.get_redis_client", return_value=None),
        patch("src.services.security.rate_limiting._get_redis_pool_client", return_value=None),
        patch("src.routers.device_link.check_rate_limit", new=check_rate_limit),
    ):
        for r in (
            await client.post(f"{BASE}/start", json=challenge),
            await client.get(f"{BASE}/BCDF2345"),
            await client.post(f"{BASE}/approve", json=challenge),
            await client.post(f"{BASE}/BCDF2345/answer", json=answer),
            await client.post(f"{BASE}/BCDF2345/poll", json={"secret": "s"}),
        ):
            assert r.status_code == 503 and r.json()["detail"]["code"] == "DEVICE_LINK_UNAVAILABLE"


async def test_limits(client, limits):
    limits["general"].return_value = (False, 121, 42)
    r = await client.post(f"{BASE}/start", json={"challenge": "c" * 43})
    assert r.status_code == 429 and r.headers["Retry-After"] == "42"
    limits["login"].return_value = (False, 60)
    r = await client.post(f"{BASE}/token", json={"grant": "g", "verifier": "v" * 43})
    assert r.status_code == 429


async def test_failed_bookkeeping_does_not_cost_the_sign_in(app, client, person):
    screen = Screen(client)
    signed_in(app, PublicUser.model_validate(person))
    grant = await approve(client, digest(screen.verifier))
    with patch("src.routers.device_link.update_login_info", new=AsyncMock(side_effect=RuntimeError)):
        assert (await screen.redeem(grant)).status_code == 200
