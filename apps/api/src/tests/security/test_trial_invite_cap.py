"""Invitations of a brand-new organization, by what it pays: a free org waits,
an org on the free trial can email a few a day, a paying one has the normal
limits, and self-hosted installs have neither rule."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlmodel import select

from src.db.org_invitations import OrgInvitation
from src.db.organization_config import OrganizationConfig
from src.services.orgs.invitations import codes, service
from src.services.orgs.invites import send_invite_email
from src.services.plans import trial
from src.services.security import account_age, rate_limiting
from src.services.security.account_age import (
    FREE_TIER_MIN_AGE_DAYS,
    TRIAL_INVITES_PER_DAY,
    enforce_free_tier_age_gate,
    is_free_tier_age_gated,
    trial_invite_cap,
)
from src.tests.fixtures.invitations import _invite, _row

# The `quiet` fixture fakes the limiter; these tests run the real one.
_REAL_LIMIT = rate_limiting.enforce_invite_rate_limit
_REAL_RELEASE = rate_limiting.release_invites


class _FakeRedis:
    def __init__(self):
        self.store, self.ttls = {}, {}

    def get(self, key):
        return str(self.store[key]).encode() if key in self.store else None

    def ttl(self, key):
        return self.ttls.get(key, -2)

    def incrby(self, key, amount):
        self.store[key] = self.store.get(key, 0) + amount
        return self.store[key]

    def expire(self, key, seconds):
        self.ttls[key] = seconds


@pytest.fixture
def limits(quiet, monkeypatch):
    redis = _FakeRedis()
    monkeypatch.setattr(rate_limiting, "get_redis_connection", lambda: redis)
    quiet.rate.side_effect = _REAL_LIMIT
    quiet.release.side_effect = _REAL_RELEASE
    return redis


@pytest.fixture
def on_saas():
    with patch.object(account_age, "_is_non_saas", return_value=False):
        yield


async def _set_plan(db, org_id, plan):
    row = (await db.execute(select(OrganizationConfig).where(OrganizationConfig.org_id == org_id))).scalars().first()
    if row is None:
        row = OrganizationConfig(org_id=org_id, config={})
    row.config = {"config_version": "2.0", "plan": plan}
    db.add(row)
    await db.commit()


async def _start_trial(db, org_id, days_ago=0.0):
    """What creating an org on SaaS leaves behind: the trial plan and its row."""
    await _set_plan(db, org_id, trial.TRIAL_PLAN)
    await trial.begin_trial(db, org_id, now=datetime.now(timezone.utc) - timedelta(days=days_ago))


def _emails(count, prefix="p"):
    return [f"{prefix}{i}@test.com" for i in range(count)]


# ── the five kinds of organization ───────────────────────────────────────


async def test_new_free_org_still_waits(world, mock_request, db, limits, on_saas):
    assert await trial_invite_cap(world.org.id, db) is None
    with pytest.raises(HTTPException) as exc:
        await _invite(world, mock_request, db)
    assert exc.value.status_code == 403 and exc.value.detail["code"] == "ACCOUNT_TOO_NEW"


async def test_new_trial_org_sends_ten_a_day(world, mock_request, db, limits, on_saas, quiet):
    await _start_trial(db, world.org.id)
    assert await trial_invite_cap(world.org.id, db) == TRIAL_INVITES_PER_DAY == 10

    out = await _invite(world, mock_request, db, _emails(8))
    assert out["summary"]["sent"] == 8
    # Three more would make 11: nothing is sent or stored, and it says why.
    with pytest.raises(HTTPException) as exc:
        await _invite(world, mock_request, db, _emails(3, "late"))
    assert exc.value.status_code == 429 and "Retry-After" in exc.value.headers
    detail = exc.value.detail
    assert detail["code"] == "TRIAL_INVITE_LIMIT"
    assert detail["max_per_day"] == 10 and detail["remaining"] == 2
    assert "10 invitations a day" in detail["message"] and "2 left" in detail["message"]
    assert quiet.send.await_count == 8 and await _row(db, "late0@test.com") is None

    assert (await _invite(world, mock_request, db, _emails(2, "late")))["summary"]["sent"] == 2


async def test_paying_org_has_the_normal_limits(world, mock_request, db, limits, on_saas):
    await _set_plan(db, world.org.id, "pro")
    assert await is_free_tier_age_gated(world.org.id, world.admin.id, db) == []
    assert await trial_invite_cap(world.org.id, db) is None
    assert (await _invite(world, mock_request, db, _emails(25)))["summary"]["sent"] == 25


@pytest.mark.parametrize("bought", ["pro", "business"])
async def test_buying_a_plan_lifts_the_trial_limit_at_once(world, mock_request, db, limits, on_saas, bought):
    await _start_trial(db, world.org.id)
    await _invite(world, mock_request, db, _emails(10))
    with pytest.raises(HTTPException):
        await _invite(world, mock_request, db, "one-more@test.com")

    # Buying the plan the trial runs on changes no plan name, only the trial.
    await _set_plan(db, world.org.id, bought)
    assert await trial.mark_converted(db, world.org.id, bought) is True
    assert await trial_invite_cap(world.org.id, db) is None
    assert (await _invite(world, mock_request, db, _emails(25, "paid")))["summary"]["sent"] == 25


async def test_self_hosted_is_never_limited(world, mock_request, db, limits):
    await _start_trial(db, world.org.id)  # even with a stray trial row
    assert await is_free_tier_age_gated(world.org.id, world.admin.id, db) == []
    assert await trial_invite_cap(world.org.id, db) is None
    assert (await _invite(world, mock_request, db, _emails(25)))["summary"]["sent"] == 25


# ── edges ────────────────────────────────────────────────────────────────


async def test_trial_limit_ends_after_the_first_week(world, db, on_saas):
    await _start_trial(db, world.org.id, days_ago=FREE_TIER_MIN_AGE_DAYS - 0.1)
    assert await trial_invite_cap(world.org.id, db) == TRIAL_INVITES_PER_DAY
    row = await trial.get_trial(db, world.org.id)
    row.started_at = datetime.now(timezone.utc) - timedelta(days=FREE_TIER_MIN_AGE_DAYS)
    db.add(row)
    await db.commit()
    assert await trial_invite_cap(world.org.id, db) is None


async def test_plan_set_without_settling_the_trial_counts_as_paid(world, db, on_saas):
    await _start_trial(db, world.org.id)
    await _set_plan(db, world.org.id, "enterprise")
    assert await trial_invite_cap(world.org.id, db) is None


async def test_trial_keeps_invite_links_and_other_gated_actions(world, mock_request, db, limits, on_saas):
    await _start_trial(db, world.org.id)
    await enforce_free_tier_age_gate(world.org.id, world.admin.id, db, action="add a custom domain")
    created = await codes.create_code(mock_request, db, world.org.id, codes.InviteCodeCreate(), world.admin)
    assert created["invite_code_uuid"]


async def test_resending_counts_against_the_trial_limit(world, mock_request, db, limits, on_saas):
    await _start_trial(db, world.org.id)
    await _invite(world, mock_request, db, _emails(9))
    rows = (await db.execute(select(OrgInvitation).where(OrgInvitation.org_id == world.org.id))).scalars().all()
    uuids = [r.invitation_uuid for r in rows]
    bulk = service.InvitationBulk(action="resend", invitation_uuids=uuids[:2])
    with pytest.raises(HTTPException) as exc:
        await service.bulk_invitations(mock_request, db, world.org.id, bulk, world.admin)
    assert exc.value.detail["code"] == "TRIAL_INVITE_LIMIT" and exc.value.detail["remaining"] == 1
    await service.resend_invitation(mock_request, db, world.org.id, uuids[0], service.InvitationResend(), world.admin)
    with pytest.raises(HTTPException) as exc:
        await service.resend_invitation(mock_request, db, world.org.id, uuids[1], service.InvitationResend(), world.admin)
    assert exc.value.detail["remaining"] == 0


async def test_a_refused_resend_uses_none_of_the_limit(world, mock_request, db, limits, on_saas, quiet):
    await _start_trial(db, world.org.id)
    await _invite(world, mock_request, db)
    old = await _row(db, "new@test.com")
    old.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.add(old)
    await db.commit()
    await _invite(world, mock_request, db)  # a newer one replaces it
    before, sent = dict(limits.store), quiet.send.await_count

    with pytest.raises(HTTPException) as exc:
        await service.resend_invitation(
            mock_request, db, world.org.id, old.invitation_uuid, service.InvitationResend(), world.admin
        )
    assert exc.value.detail["code"] == "INVITATION_SUPERSEDED"
    bulk = service.InvitationBulk(action="resend", invitation_uuids=[old.invitation_uuid])
    out = await service.bulk_invitations(mock_request, db, world.org.id, bulk, world.admin)
    assert out["results"][0]["status"] == "failed"
    assert limits.store == before and quiet.send.await_count == sent


async def test_the_plain_invite_email_counts_too(world, mock_request, db, limits, on_saas):
    await _start_trial(db, world.org.id)
    with patch("src.services.orgs.invites.send_invitation_email", return_value={"id": "email"}) as send:
        for email in _emails(10):
            assert await send_invite_email(world.org, None, world.admin, email, mock_request, db) is True
        with pytest.raises(HTTPException) as exc:
            await send_invite_email(world.org, None, world.admin, "late@test.com", mock_request, db)
    assert exc.value.detail["code"] == "TRIAL_INVITE_LIMIT" and send.call_count == 10


def test_a_plan_is_only_offered_when_it_would_help(limits):
    _REAL_LIMIT(4, 7, rate_limiting.INVITE_USER_MAX_PER_DAY)  # their paying org, all day's worth
    with pytest.raises(HTTPException) as exc:
        _REAL_LIMIT(1, 7, 1, trial_cap=10)
    assert exc.value.detail["code"] == "RATE_LIMITED"


def test_opening_more_trials_does_not_raise_the_limit(limits):
    _REAL_LIMIT(1, 7, 6, trial_cap=10)
    # Same person, second trial org: only 4 left between them.
    with pytest.raises(HTTPException) as exc:
        _REAL_LIMIT(2, 7, 5, trial_cap=10)
    assert exc.value.detail["remaining"] == 4
    # Another person's trial, and this person's paying org, are not affected.
    _REAL_LIMIT(3, 8, 10, trial_cap=10)
    _REAL_LIMIT(4, 7, 25)


def test_two_people_share_their_trial_org_limit(limits):
    _REAL_LIMIT(1, 7, 6, trial_cap=10)
    with pytest.raises(HTTPException):
        _REAL_LIMIT(1, 8, 5, trial_cap=10)
    # The refused send reserved nothing.
    assert limits.store == {
        "rate_limit:invite_send:org:1": 6,
        "rate_limit:invite_send:user:7": 6,
        "rate_limit:invite_send:trial_user:7": 6,
    }
