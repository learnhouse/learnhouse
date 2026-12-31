"""Checking an API token must not hold up the other requests of the process."""

import asyncio
import threading
from datetime import datetime, timedelta

import pytest

from src.db.api_tokens import APIToken
from src.security import security
from src.security.security import (
    security_hash_token,
    security_verify_token,
    security_verify_token_async,
)
from src.services.api_tokens import api_tokens as api_tokens_service
from src.services.api_tokens.api_tokens import last_used_write, validate_api_token_for_auth

TOKEN = "lh_offloop0123456789"  # fake test token  gitleaks:allow


@pytest.fixture(autouse=True)
def forget_tokens():
    security._verified_tokens.clear()
    yield
    security._verified_tokens.clear()


@pytest.fixture
def checks(monkeypatch):
    """The threads the slow check ran on, one entry per check."""
    threads = []

    def spy(token, stored_hash):
        threads.append(threading.get_ident())
        return security_verify_token(token, stored_hash)

    monkeypatch.setattr(security, "security_verify_token", spy)
    return threads


async def test_the_slow_check_leaves_the_event_loop_free(checks):
    assert await security_verify_token_async(TOKEN, security_hash_token(TOKEN))
    assert checks and threading.get_ident() not in checks


async def test_requests_that_arrive_together_share_one_check(checks):
    stored = security_hash_token(TOKEN)
    assert all(await asyncio.gather(*[security_verify_token_async(TOKEN, stored) for _ in range(40)]))
    # One per worker at most: the rest find the answer.
    assert len(checks) <= security._token_check_pool._max_workers

    before = len(checks)
    assert await security_verify_token_async(TOKEN, stored)
    assert len(checks) == before


async def test_a_wrong_token_is_refused_every_time(checks):
    stored = security_hash_token(TOKEN)
    assert await security_verify_token_async(TOKEN, stored)
    for _ in range(2):
        assert not await security_verify_token_async(TOKEN + "x", stored)
    assert len(checks) == 3
    assert len(security._verified_tokens) == 1


async def test_a_regenerated_token_is_checked_against_its_new_hash():
    assert await security_verify_token_async(TOKEN, security_hash_token(TOKEN))
    assert not await security_verify_token_async(TOKEN, security_hash_token("lh_another0123456789"))


async def test_a_legacy_hash_still_works():
    import hashlib

    stored = hashlib.sha256(TOKEN.encode()).hexdigest()
    assert await security_verify_token_async(TOKEN, stored)
    assert not await security_verify_token_async(TOKEN + "x", stored)


async def test_what_is_remembered_is_bounded_and_holds_no_token(monkeypatch):
    monkeypatch.setattr(security, "_VERIFIED_TOKENS_MAX", 2)
    monkeypatch.setattr(security, "security_verify_token", lambda token, stored: True)
    for n in range(5):
        assert await security_verify_token_async(f"{TOKEN}{n}", "$argon2id$fake")
    assert len(security._verified_tokens) == 2
    assert all(len(key) == 32 and TOKEN.encode() not in key for key in security._verified_tokens)


async def _token(db, org, admin_user, **values) -> APIToken:
    now = str(datetime.now())
    record = APIToken(**{
        "token_uuid": "apitoken_offloop", "name": "Script", "description": "", "token_prefix": TOKEN[:12],
        "token_hash": security_hash_token(TOKEN), "org_id": org.id, "created_by_user_id": admin_user.id,
        "creation_date": now, "update_date": now, "is_active": True, "last_used_at": now, **values,
    })
    db.add(record)
    await db.commit()
    return record


async def test_a_revoked_token_stops_working_at_once(db, org, admin_user):
    record = await _token(db, org, admin_user)
    assert await validate_api_token_for_auth(TOKEN, db) is not None

    record.is_active = False
    db.add(record)
    await db.commit()
    assert await validate_api_token_for_auth(TOKEN, db) is None


async def test_an_expired_token_stops_working_at_once(db, org, admin_user):
    record = await _token(db, org, admin_user)
    assert await validate_api_token_for_auth(TOKEN, db) is not None

    record.expires_at = str(datetime.now() - timedelta(minutes=1))
    db.add(record)
    await db.commit()
    assert await validate_api_token_for_auth(TOKEN, db) is None


async def test_only_one_request_at_a_time_writes_last_used(db, org, admin_user):
    long_ago = str(datetime.now() - timedelta(hours=1))
    record = await _token(db, org, admin_user, last_used_at=long_ago)

    # Another request is in the middle of the write: this one goes through
    # without waiting for the row.
    with last_used_write(record.token_uuid) as mine:
        assert mine
        assert await validate_api_token_for_auth(TOKEN, db) is not None
        await db.refresh(record)
        assert record.last_used_at == long_ago

    assert await validate_api_token_for_auth(TOKEN, db) is not None
    await db.refresh(record)
    assert record.last_used_at != long_ago
    assert not api_tokens_service._last_used_writes


def test_a_failed_write_lets_the_next_request_try():
    with pytest.raises(RuntimeError):
        with last_used_write("apitoken_failing"):
            raise RuntimeError("database went away")
    with last_used_write("apitoken_failing") as mine:
        assert mine
