"""last_used_at is written at most every few minutes per token."""

from datetime import datetime, timedelta, timezone

from src.db.api_tokens import APIToken
from src.db.backoffice_api_tokens import BackofficeAPIToken
from src.security.security import security_hash_token
from src.services.api_tokens.api_tokens import (
    LAST_USED_WRITE_INTERVAL_SECONDS,
    last_used_is_stale,
    validate_api_token_for_auth,
)
from src.services.api_tokens.backoffice_api_tokens import validate_backoffice_token_for_auth


def test_last_used_is_stale():
    now = datetime(2026, 11, 29, 12, 0, 0)
    assert last_used_is_stale(None, now)
    assert last_used_is_stale("", now)
    assert last_used_is_stale("not a date", now)
    assert not last_used_is_stale(str(now - timedelta(seconds=30)), now)
    assert last_used_is_stale(str(now - timedelta(seconds=LAST_USED_WRITE_INTERVAL_SECONDS)), now)
    # Timezone-aware values compare against an aware or naive now.
    aware = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
    assert not last_used_is_stale((aware - timedelta(seconds=10)).isoformat(), aware)
    local = datetime.now()
    assert not last_used_is_stale((local.astimezone(timezone.utc) - timedelta(seconds=10)).isoformat(), local)
    assert last_used_is_stale((datetime.now(timezone.utc) - timedelta(hours=1)).isoformat())


async def test_org_token_skips_the_write_when_recently_used(db, org, admin_user):
    token = "lh_throttle0123456789"  # fake test token  gitleaks:allow
    recent = str(datetime.now() - timedelta(seconds=20))
    record = APIToken(
        token_uuid="apitoken_throttle",
        name="Busy",
        description="called in a loop",
        token_prefix=token[:12],
        token_hash=security_hash_token(token),
        org_id=org.id,
        created_by_user_id=admin_user.id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
        is_active=True,
        last_used_at=recent,
    )
    db.add(record)
    await db.commit()

    assert await validate_api_token_for_auth(token, db) is not None
    await db.refresh(record)
    assert record.last_used_at == recent

    record.last_used_at = str(datetime.now() - timedelta(hours=1))
    db.add(record)
    await db.commit()
    assert await validate_api_token_for_auth(token, db) is not None
    await db.refresh(record)
    assert not last_used_is_stale(record.last_used_at)


async def test_backoffice_token_skips_the_write_when_recently_used(db, admin_user):
    token = "lh_sa_throttle0123456789"  # fake test token  gitleaks:allow
    recent = str(datetime.now() - timedelta(seconds=20))
    record = BackofficeAPIToken(
        token_uuid="satoken_throttle",
        name="Busy SA",
        token_prefix=token[:15],
        token_hash=security_hash_token(token),
        created_by_user_id=admin_user.id,
        creation_date=str(datetime.now()),
        update_date=str(datetime.now()),
        is_active=True,
        last_used_at=recent,
    )
    db.add(record)
    await db.commit()

    assert await validate_backoffice_token_for_auth(token, db) is not None
    await db.refresh(record)
    assert record.last_used_at == recent
