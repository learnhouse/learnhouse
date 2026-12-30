"""Keep signup answers per organization

Adds ``org_signup_answers`` (one row per organization and person) and copies the
answers already collected into it. Until now they were all in
``user.extra_metadata``, one flat dict per account, which does not say which
organization an answer was given to. So an answer is copied only when that is
clear:

- it answers a field one of the person's organizations declares (switched on or
  off) and no other organization of theirs declares the same key;
- when several do, it is copied to none of them. Required fields are asked again
  at the person's next visit.

Every membership of a person who has answers gets a row, empty when nothing was
copied: the row marks the person as handled, so running the copy again
(``cli.py backfill-signup-answers``) only looks at people without one.

``user.extra_metadata`` is left as it is. The previous release may still be
serving while this runs, and it reads and writes that column.

Revision ID: s1g4n7a2w5r8
Revises: p4u8b1s6h2n9
Create Date: 2026-12-27 12:00:00.000000
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 's1g4n7a2w5r8'
down_revision: Union[str, None] = 'p4u8b1s6h2n9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'org_signup_answers'
INDEX = 'ix_org_signup_answers_user'
# Support accounts keep their own marker in user.extra_metadata, not answers.
SUPPORT_MARKER = 'impersonation_shadow'
BATCH = 1000

_JSON = postgresql.JSONB().with_variant(sa.JSON(), 'sqlite')

users = sa.table('user', sa.column('id', sa.Integer), sa.column('signup_method', sa.String),
                 sa.column('extra_metadata', _JSON))
memberships = sa.table('userorganization', sa.column('user_id', sa.Integer), sa.column('org_id', sa.Integer))
configs = sa.table('organizationconfig', sa.column('org_id', sa.Integer), sa.column('config', sa.JSON))
answers_table = sa.table(TABLE, sa.column('org_id', sa.Integer), sa.column('user_id', sa.Integer),
                         sa.column('answers', _JSON), sa.column('updated_at', sa.DateTime(timezone=True)))


def _declared_keys(config) -> set[str]:
    """The keys of an organization's signup fields, switched on or off."""
    if not isinstance(config, dict):
        return set()
    section = config.get('customization' if str(config.get('config_version', '1.0')).startswith('2') else 'general')
    signup = section.get('signup_fields') if isinstance(section, dict) else None
    fields = signup.get('fields') if isinstance(signup, dict) else None
    return {f['key'] for f in fields or [] if isinstance(f, dict) and isinstance(f.get('key'), str) and f['key']}


def _rows_to_copy(bind, has_table: bool) -> list[dict]:
    people = {
        row.id: row.extra_metadata
        for row in bind.execute(sa.select(users).where(users.c.extra_metadata.is_not(None)))
        if isinstance(row.extra_metadata, dict) and row.extra_metadata
        and SUPPORT_MARKER not in row.extra_metadata and row.signup_method != SUPPORT_MARKER
    }
    if has_table and people:
        for user_id in bind.execute(sa.select(answers_table.c.user_id).distinct()).scalars():
            people.pop(user_id, None)
    if not people:
        return []
    declared = {row.org_id: _declared_keys(row.config) for row in bind.execute(sa.select(configs))}
    orgs_of = defaultdict(set)
    # Old databases can hold memberships without an organization.
    for row in bind.execute(sa.select(memberships).where(memberships.c.org_id.is_not(None))):
        if row.user_id in people:
            orgs_of[row.user_id].add(row.org_id)

    now = datetime.now(timezone.utc)
    rows = []
    for user_id, orgs in sorted(orgs_of.items()):
        given = people[user_id]
        if isinstance(given.get('signup_fields'), dict):  # how some API clients group them
            given = {**given, **given['signup_fields']}
        asked_by = Counter(key for org_id in orgs for key in declared.get(org_id, ()))
        for org_id in sorted(orgs):
            kept = {k: v for k, v in given.items() if k in declared.get(org_id, ()) and asked_by[k] == 1}
            rows.append({'org_id': org_id, 'user_id': user_id, 'answers': kept, 'updated_at': now})
    return rows


def copy_answers(bind) -> dict[str, int]:
    """Copy answers for people who have no row yet. Also run by
    ``cli.py backfill-signup-answers``."""
    rows = _rows_to_copy(bind, has_table=True)
    _insert(bind, rows)
    return {'people': len({r['user_id'] for r in rows}), 'copied': sum(1 for r in rows if r['answers'])}


def _insert(bind, rows: list[dict]) -> None:
    for start in range(0, len(rows), BATCH):
        bind.execute(sa.insert(answers_table), rows[start:start + BATCH])


def upgrade() -> None:
    bind = op.get_bind()
    has_table = sa.inspect(bind).has_table(TABLE)
    # Worked out before the table exists: its foreign keys block writes to the
    # user table from here to the commit.
    rows = _rows_to_copy(bind, has_table)
    if not has_table:
        op.create_table(
            TABLE,
            sa.Column('org_id', sa.Integer(), sa.ForeignKey('organization.id', ondelete='CASCADE'), primary_key=True),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), primary_key=True),
            sa.Column('answers', _JSON, nullable=False, server_default='{}'),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(INDEX, TABLE, ['user_id'])
    _insert(bind, rows)


def downgrade() -> None:
    """Merge the answers back into the one dict per account. It can hold a key
    once, so where two organizations have it, the last one updated stays."""
    bind = op.get_bind()
    merged: dict[int, dict] = defaultdict(dict)
    for row in bind.execute(sa.select(answers_table).order_by(answers_table.c.updated_at, answers_table.c.org_id)):
        if row.answers:
            merged[row.user_id].update(row.answers)
    ids = sorted(merged)
    for start in range(0, len(ids), BATCH):
        batch = ids[start:start + BATCH]
        current = {
            row.id: row.extra_metadata
            for row in bind.execute(sa.select(users.c.id, users.c.extra_metadata).where(users.c.id.in_(batch)))
        }
        bind.execute(
            sa.update(users).where(users.c.id == sa.bindparam('account')).values(extra_metadata=sa.bindparam('merged')),
            [{'account': i, 'merged': {**(current[i] if isinstance(current.get(i), dict) else {}), **merged[i]}}
             for i in batch],
        )
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_table(TABLE)
