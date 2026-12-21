"""Organization slug history: old addresses keep redirecting

Adds ``organization_slug_history``: one row per address an organization used
before its current one. The web redirects an old address to the current one,
and an old address can't be claimed by another organization. The row goes
with its organization (``ON DELETE CASCADE``).

Checks the live schema first: part of the production schema came from
``create_all``, so the table may already exist.

Revision ID: s1u9h1s7o4r2
Revises: d7e1m0r3v0a1
Create Date: 2026-12-18 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 's1u9h1s7o4r2'
down_revision: Union[str, None] = 'd7e1m0r3v0a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'organization_slug_history'


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
            sa.Column('old_slug', sa.String(length=63), nullable=False),
            sa.Column(
                'org_id',
                sa.Integer(),
                sa.ForeignKey('organization.id', ondelete='CASCADE'),
                nullable=False,
            ),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        )
    indexes = {ix['name'] for ix in sa.inspect(op.get_bind()).get_indexes(TABLE)}
    if f'ix_{TABLE}_old_slug' not in indexes:
        op.create_index(f'ix_{TABLE}_old_slug', TABLE, ['old_slug'], unique=True)
    if f'ix_{TABLE}_org_id' not in indexes:
        op.create_index(f'ix_{TABLE}_org_id', TABLE, ['org_id'])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE):
        op.drop_table(TABLE)
