"""A slow DNS server must not stop the API process.

``socket.getaddrinfo`` blocks. When it runs on the event loop, every other
request waits for it. Each test makes the lookup wait for another coroutine
on the same loop, which can only finish while the loop is free.
"""

import asyncio
import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from src.db.custom_domains import CustomDomain
from src.db.webhooks import WebhookEndpoint, WebhookEndpointCreate, WebhookEndpointUpdate
from src.routers.integrations import zapier
from src.services.email import utils as email_utils
from src.services.orgs.custom_domains import check_domain_ssl_status, verify_domain_dns
from src.services.utils import link_preview
from src.services.webhooks import dispatch, webhooks

_PUBLIC_ADDRESS = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
_SLOW_HOSTS = {"example.com", "learn.example.com", "slow.example.com", "txt.example.com"}
_REAL_ASYNC_CLIENT = httpx.AsyncClient
_REAL_GETADDRINFO = socket.getaddrinfo


@pytest.fixture
async def slow_dns():
    """Replace DNS for example.com with a blocking lookup.

    Yields one entry per lookup: whether another coroutine ran during it.
    Other hosts (a local Redis, say) resolve as usual.
    """
    loop = asyncio.get_running_loop()
    loop_was_free = []

    async def other_request():
        return True

    def lookup(host, *args, **kwargs):
        if host not in _SLOW_HOSTS:
            return _REAL_GETADDRINFO(host, *args, **kwargs)
        pending = asyncio.run_coroutine_threadsafe(other_request(), loop)
        try:
            loop_was_free.append(pending.result(timeout=1))
        except TimeoutError:
            loop_was_free.append(False)
        return _PUBLIC_ADDRESS

    with patch("socket.getaddrinfo", side_effect=lookup):
        yield loop_was_free


def _client(handler):
    return _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler))


async def test_link_preview_lookup_leaves_the_loop_free_on_every_hop(slow_dns):
    def handler(request):
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "https://example.com/final"})
        return httpx.Response(
            200, headers={"content-type": "text/html"}, content=b"<title>Tides</title>"
        )

    with patch.object(
        link_preview.httpx, "AsyncClient", lambda **_kwargs: _client(handler)
    ), patch.object(link_preview, "assert_connected_peer_allowed"):
        preview = await link_preview.fetch_link_preview("https://example.com/start")

    assert preview["title"] == "Tides"
    assert slow_dns == [True, True]


async def test_webhook_delivery_lookup_leaves_the_loop_free(db, slow_dns):
    @asynccontextmanager
    async def session_factory():
        yield db

    endpoint = dispatch._EndpointInfo(
        id=1,
        webhook_uuid="webhook_1",
        url="https://example.com/hook",
        secret_encrypted="encrypted-secret",
        events=["course_created"],
    )
    client = _client(lambda _request: httpx.Response(200, content=b"ok"))

    with patch.object(dispatch, "_async_session_factory", session_factory), patch.object(
        dispatch, "decrypt_secret", return_value="plaintext-secret"
    ), patch.object(dispatch, "assert_connected_peer_allowed"), patch.object(
        dispatch, "_get_webhook_client", return_value=client
    ), patch.object(dispatch, "_prune_delivery_logs", new=AsyncMock()):
        await dispatch._deliver_to_endpoint(
            endpoint, "course_created", 42, {"course_uuid": "course_123"}
        )
    await client.aclose()

    assert slow_dns == [True]


async def test_webhook_url_checks_leave_the_loop_free(
    db, org, admin_user, mock_request, slow_dns
):
    with patch.object(
        webhooks, "require_org_role_permission", new=AsyncMock()
    ), patch.object(webhooks, "encrypt_secret", return_value="encrypted-secret"):
        created = await webhooks.create_webhook_endpoint(
            mock_request,
            db,
            org.id,
            WebhookEndpointCreate(url="https://example.com/hook", events=["course_created"]),
            admin_user,
        )
        assert slow_dns == [True]

        updated = await webhooks.update_webhook_endpoint(
            mock_request,
            db,
            org.id,
            created.webhook_uuid,
            WebhookEndpointUpdate(url="https://example.com/other"),
            admin_user,
        )

    assert updated.url == "https://example.com/other"
    assert slow_dns == [True, True]


async def test_zapier_subscription_url_check_leaves_the_loop_free(slow_dns):
    api_user = SimpleNamespace(
        org_id=7,
        created_by_user_id=3,
        rights={"users": {"action_read": True}, "courses": {"action_read": True}},
    )
    session = MagicMock(commit=AsyncMock(), refresh=AsyncMock())
    payload = zapier.ZapierSubscriptionCreate(
        target_url="https://example.com/hook", event="course_created", zap_id="z", zap_name="n"
    )

    with patch.object(zapier, "require_org_admin", new=AsyncMock()), patch.object(
        zapier, "encrypt_secret", return_value="encrypted-secret"
    ), patch.object(zapier, "_enforce_webhook_rate_limit"), patch.object(
        zapier, "enforce_webhook_endpoint_cap", new=AsyncMock()
    ):
        await zapier.zapier_create_subscription(MagicMock(), payload, ctx=(api_user, session))

    assert isinstance(session.add.call_args.args[0], WebhookEndpoint)
    assert slow_dns == [True]


async def test_domain_ssl_check_leaves_the_loop_free(
    db, org, admin_user, mock_request, slow_dns
):
    domain = CustomDomain(
        domain_uuid="domain_slow",
        domain="slow.example.com",
        org_id=org.id,
        status="verified",
        verification_token="token",
        creation_date="2024-01-01T00:00:00",
        update_date="2024-01-01T00:00:00",
    )
    db.add(domain)
    await db.commit()

    with patch("socket.create_connection", side_effect=ConnectionRefusedError("refused")):
        result = await check_domain_ssl_status(
            mock_request, db, org.id, "domain_slow", admin_user
        )

    assert result["status"] == "provisioning"
    # The address check, then the lookup made when connecting
    assert slow_dns == [True, True]


async def test_domain_verification_lookup_leaves_the_loop_free(db, org, monkeypatch):
    monkeypatch.delenv("LEARNHOUSE_CUSTOM_DOMAIN_DEV_MODE", raising=False)
    domain = CustomDomain(
        domain_uuid="domain_txt",
        domain="txt.example.com",
        org_id=org.id,
        status="pending",
        verification_token="token",
        creation_date="2024-01-01T00:00:00",
        update_date="2024-01-01T00:00:00",
    )
    db.add(domain)
    await db.commit()

    loop = asyncio.get_running_loop()
    loop_was_free = []

    async def other_request():
        return True

    def resolve(_name, _rdtype):
        pending = asyncio.run_coroutine_threadsafe(other_request(), loop)
        try:
            loop_was_free.append(pending.result(timeout=1))
        except TimeoutError:
            loop_was_free.append(False)
        return ['"learnhouse-verify=token"']

    with patch("dns.resolver.resolve", side_effect=resolve):
        verified, _message = await verify_domain_dns(domain, db, org.slug)

    assert verified
    assert loop_was_free == [True]


async def test_email_link_origin_check_leaves_the_loop_free():
    """The origin check re-reads a custom domain's DNS before trusting it."""
    loop = asyncio.get_running_loop()
    loop_was_free = []

    async def other_request():
        return True

    def points_at_platform(_domain, _slug=""):
        pending = asyncio.run_coroutine_threadsafe(other_request(), loop)
        try:
            loop_was_free.append(pending.result(timeout=1))
        except TimeoutError:
            loop_was_free.append(False)
        return True

    request = SimpleNamespace(headers={"origin": "https://learn.example.com"})
    hosting = SimpleNamespace(
        tenancy="single", domain="localhost", frontend_domain="localhost", ssl=True
    )
    with patch.object(
        email_utils, "get_learnhouse_config", return_value=SimpleNamespace(hosting_config=hosting)
    ), patch.object(email_utils, "_is_allowed_base_url", side_effect=points_at_platform):
        url = await email_utils.get_org_signup_base_url("org", request)

    assert url == "https://learn.example.com"
    assert loop_was_free == [True]
