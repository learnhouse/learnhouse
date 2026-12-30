"""Where signup answers are read and written.

Every function takes the organization the answers were given to. There is no
way to ask for a person's answers across organizations, and nothing here reads
``User.extra_metadata``: that column is account data, shared by every
organization the person belongs to.

Reads only return people who are members right now. Someone who left, or who
was invited and has not joined yet, keeps a row nobody can read.
"""

from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from src.db.org_signup_answers import OrgSignupAnswers
from src.db.organization_config import SignupFieldItem
from src.db.user_organizations import UserOrganization


async def get_stored_answers(
    org_id: int, db_session, user_ids: Optional[Iterable[int]] = None
) -> dict[int, dict]:
    """Everything the org's members answered, by user id, including answers to
    fields the org has since switched off. ``user_ids`` limits it to some
    members; people without a stored answer are left out."""
    statement = (
        select(OrgSignupAnswers.user_id, OrgSignupAnswers.answers)
        .join(
            UserOrganization,
            (UserOrganization.user_id == OrgSignupAnswers.user_id)
            & (UserOrganization.org_id == OrgSignupAnswers.org_id),
        )
        .where(OrgSignupAnswers.org_id == org_id)
    )
    if user_ids is not None:
        ids = list(user_ids)
        if not ids:
            return {}
        statement = statement.where(OrgSignupAnswers.user_id.in_(ids))  # type: ignore[attr-defined]
    rows = (await db_session.execute(statement)).all()
    return {user_id: dict(answers) for user_id, answers in rows if answers}


async def get_answers(
    org_id: int,
    db_session,
    user_ids: Optional[Iterable[int]] = None,
    fields: Optional[list[SignupFieldItem]] = None,
) -> dict[int, dict]:
    """The members' answers to the fields the org asks for today, by user id.
    ``fields`` skips loading them when the caller already has them."""
    if fields is None:
        from src.services.orgs.signup_fields import get_org_signup_fields

        fields = await get_org_signup_fields(org_id, db_session)
    keys = {f.key for f in fields}
    if not keys:
        return {}
    stored = await get_stored_answers(org_id, db_session, user_ids)
    return {
        user_id: {k: v for k, v in answers.items() if k in keys}
        for user_id, answers in stored.items()
    }


async def get_member_answers(
    org_id: int, user_id: int, db_session, fields: Optional[list[SignupFieldItem]] = None
) -> dict:
    """One member's answers to the fields the org asks for today."""
    return (await get_answers(org_id, db_session, [user_id], fields)).get(user_id, {})


async def save_answers(
    org_id: int, user_id: int, values: dict, db_session, *, remove: Iterable[str] = ()
) -> dict:
    """Merge ``values`` into what the person told this org, dropping the keys
    in ``remove``, and return the result. The caller commits, and has checked
    that the values answer fields of this org."""
    statement = (
        select(OrgSignupAnswers)
        .where(OrgSignupAnswers.org_id == org_id, OrgSignupAnswers.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    row = (await db_session.execute(statement)).scalars().first()
    if row is None:
        try:
            async with db_session.begin_nested():
                row = OrgSignupAnswers(org_id=org_id, user_id=user_id)
                db_session.add(row)
        except IntegrityError:
            # Another request stored the person's first answers meanwhile.
            row = (await db_session.execute(statement)).scalars().one()
    dropped = set(remove)
    row.answers = {k: v for k, v in {**(row.answers or {}), **values}.items() if k not in dropped}
    row.updated_at = datetime.now(timezone.utc)
    db_session.add(row)
    return row.answers


def answers_in_metadata(metadata: dict) -> dict:
    """The answers in the JSON an API client provisions an account with: its
    keys, plus those under ``signup_fields`` when it groups them there."""
    nested = metadata.get("signup_fields")
    return {**metadata, **nested} if isinstance(nested, dict) else dict(metadata)


async def delete_answers(user_id: int, db_session, org_id: Optional[int] = None) -> None:
    """Erase what the person told ``org_id``, or every org when it is None.
    The caller commits."""
    statement = delete(OrgSignupAnswers).where(OrgSignupAnswers.user_id == user_id)  # type: ignore[arg-type]
    if org_id is not None:
        statement = statement.where(OrgSignupAnswers.org_id == org_id)  # type: ignore[arg-type]
    await db_session.execute(statement)
