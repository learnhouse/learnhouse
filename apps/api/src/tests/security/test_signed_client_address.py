"""The visitor's address as signed by the web server (apps/web/lib/auth/clientAddress.ts).

A proxy between the web server and the API replaces X-Forwarded-For with the web
server's own address, so these requests all carry the same forwarded headers.
"""

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime
from unittest.mock import patch

import fakeredis
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from src.core.events.database import get_db_session
from src.db.users import AnonymousUser, User
from src.routers.auth import router as auth_router
from src.security.auth import get_current_user
from src.security.security import security_hash_password
from src.services.security.rate_limiting import (
    CLIENT_ADDRESS_HEADER,
    check_login_rate_limit,
    check_signup_rate_limit,
    get_client_ip,
)

KEY = "test-shared-key"
GATEWAY = "10.0.0.5"
WEB_SERVER = "10.0.0.9"
VISITOR_A = "8.8.4.4"
VISITOR_B = "1.1.1.1"

# The same value is checked by the web app in apps/web/tests/client-address.test.mjs.
VECTOR = (
    "eyJmb3J3YXJkZWRGb3IiOiI4LjguNC40IiwicmVhbElwIjoiOC44LjQuNCIsImlhdCI6MTgwMDAwMDAwMDAwMH0"
    ".5bR_NBw66zlB_-6e5f6H1xwDWN7QtXsrzfLxlDuaxog"
)
VECTOR_TIME = 1_800_000_000


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _signed(forwarded, real_ip="", key=KEY, age=0) -> str:
    iat = int((time.time() - age) * 1000)
    body = _b64(json.dumps({"forwardedFor": forwarded, "realIp": real_ip, "iat": iat}).encode())
    derived = hmac.new(key.encode(), b"learnhouse/client-address/v1", hashlib.sha256).digest()
    return f"{body}.{_b64(hmac.new(derived, body.encode(), hashlib.sha256).digest())}"


def _headers(signed=None) -> dict:
    headers = {"X-Forwarded-For": WEB_SERVER, "X-Real-IP": WEB_SERVER}
    if signed is not None:
        headers[CLIENT_ADDRESS_HEADER] = signed
    return headers


def _request(signed=None, peer=GATEWAY) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in _headers(signed).items()],
            "client": (peer, 1234),
        }
    )


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("CLOUD_INTERNAL_KEY", KEY)
    monkeypatch.delenv("LEARNHOUSE_SECURITY__TRUST_PROXY_HEADERS", raising=False)


@pytest.fixture
def redis():
    r = fakeredis.FakeRedis()
    with patch("src.services.security.rate_limiting.get_redis_connection", return_value=r):
        yield r


class TestGetClientIp:
    def test_reads_the_value_the_web_app_produces(self):
        with patch("src.services.security.rate_limiting.time.time", return_value=VECTOR_TIME):
            assert get_client_ip(_request(VECTOR)) == VISITOR_A

    def test_signed_address_wins_over_the_web_servers_own(self):
        assert get_client_ip(_request(_signed(VISITOR_A))) == VISITOR_A

    def test_signed_list_is_read_from_the_right(self):
        signed = _signed(f"9.9.9.9, {VISITOR_A}, 10.0.0.2")
        assert get_client_ip(_request(signed)) == VISITOR_A

    @pytest.mark.parametrize(
        "faked",
        [
            VISITOR_A,
            "",
            ".",
            "not.a.signature",
            "\xe9.\xe9",
            _signed(VISITOR_A, key="another-key"),
            _signed(VISITOR_A, key=""),
            _signed(VISITOR_A).split(".")[0],
            _signed(VISITOR_B).split(".")[0] + "." + _signed(VISITOR_A).split(".")[1],
        ],
        # The values hold the current time: fixed names keep parallel runs in step.
        ids=[
            "bare address",
            "empty",
            "only a dot",
            "not a signature",
            "not ascii",
            "another key",
            "empty key",
            "no signature",
            "signature of another address",
        ],
    )
    def test_faked_header_changes_nothing(self, faked):
        assert get_client_ip(_request(faked)) == get_client_ip(_request())
        # Straight from the internet, with no proxy in between.
        assert get_client_ip(_request(faked, peer="9.9.9.9")) == "9.9.9.9"

    @pytest.mark.parametrize("age", [3600, -3600])
    def test_old_or_future_signature_is_ignored(self, age):
        assert get_client_ip(_request(_signed(VISITOR_A, age=age))) == WEB_SERVER

    def test_signed_junk_is_ignored(self):
        assert get_client_ip(_request(_signed("junk", "junk"))) == WEB_SERVER
        assert get_client_ip(_request(_signed(None, 5))) == WEB_SERVER

    def test_without_a_key_nothing_is_trusted(self, monkeypatch):
        monkeypatch.delenv("CLOUD_INTERNAL_KEY")
        assert get_client_ip(_request(_signed(VISITOR_A, key=""))) == WEB_SERVER
        assert get_client_ip(_request(_signed(VISITOR_A))) == WEB_SERVER

    def test_trust_switch_off_uses_direct_peer(self, monkeypatch):
        monkeypatch.setenv("LEARNHOUSE_SECURITY__TRUST_PROXY_HEADERS", "false")
        assert get_client_ip(_request(_signed(VISITOR_A))) == GATEWAY


class TestPerVisitorLimits:
    @pytest.mark.parametrize(
        "check,limit", [(check_login_rate_limit, 30), (check_signup_rate_limit, 10)]
    )
    def test_two_visitors_behind_one_web_server_have_their_own(self, redis, check, limit):
        for _ in range(limit):
            assert check(_request(_signed(VISITOR_A)))[0]
        assert not check(_request(_signed(VISITOR_A)))[0]
        assert check(_request(_signed(VISITOR_B)))[0]

    def test_rotating_a_faked_header_does_not_reset_the_limit(self, redis):
        for i in range(30):
            assert check_login_rate_limit(_request(_signed(f"8.8.4.{i}", key="guess")))[0]
        assert not check_login_rate_limit(_request(_signed("8.8.5.1", key="guess")))[0]


class TestLogin:
    @pytest.fixture
    async def client(self, db, redis):
        app = FastAPI()
        app.include_router(auth_router, prefix="/api/v1/auth")
        app.dependency_overrides[get_db_session] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: AnonymousUser()
        transport = ASGITransport(app=app, client=(GATEWAY, 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            yield c

    @pytest.fixture
    async def user(self, db):
        user = User(
            username="visitor",
            first_name="Test",
            last_name="Visitor",
            email="visitor@test.com",
            password=security_hash_password("a-long-test-password"),
            user_uuid="user_visitor",
            email_verified=True,
            creation_date=str(datetime.now()),
            update_date=str(datetime.now()),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    async def test_records_the_visitor_and_limits_only_them(self, client, db, redis, user):
        form = {"username": "visitor@test.com", "password": "a-long-test-password"}
        redis.setex(f"rate_limit:login:{VISITOR_A}", 300, 30)

        blocked = await client.post(
            "/api/v1/auth/login", data=form, headers=_headers(_signed(VISITOR_A))
        )
        assert blocked.status_code == 429

        allowed = await client.post(
            "/api/v1/auth/login", data=form, headers=_headers(_signed(VISITOR_B))
        )
        assert allowed.status_code == 200
        await db.refresh(user)
        assert user.last_login_ip == VISITOR_B
