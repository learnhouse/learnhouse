"""Membership rows loaded for several organizations at once, or taken over from
another session, answer later checks without a query."""

from unittest.mock import patch

from src.security import org_auth


async def test_rows_are_loaded_once_and_can_be_handed_over(db, engine, org, other_org, admin_user):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from sqlmodel.ext.asyncio.session import AsyncSession

    pairs = await org_auth.load_user_org_pairs(admin_user.id, [org.id, other_org.id], db)
    assert list(pairs) == [org.id]
    with patch.object(org_auth, "_membership_pairs", side_effect=AssertionError("asked again")):
        await org_auth.prime_user_org_rows(admin_user.id, [org.id], db)
        assert len(await org_auth.get_user_org_rows(admin_user.id, org.id, db)) == 1

    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as other:
        await org_auth.adopt_user_org_pairs(admin_user.id, org.id, pairs[org.id], other)
        with patch.object(org_auth, "_membership_pairs", side_effect=AssertionError("asked again")):
            assert (await org_auth.get_user_org_rows(admin_user.id, org.id, other))[0].org_id == org.id
        await org_auth.adopt_user_org_pairs(admin_user.id, 99, [(pairs[org.id][0][0], None)], other)
        await org_auth.prime_user_org_rows(admin_user.id, [other_org.id], other)
