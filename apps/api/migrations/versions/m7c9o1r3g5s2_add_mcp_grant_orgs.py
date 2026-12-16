"""Let one MCP connection cover several organizations

``mcp_oauth_grant`` gains ``all_orgs`` and ``session_org_id``, and
``mcp_oauth_grant_org`` lists the organizations a connection covers besides
``org_id`` (or, for an all-organizations connection, the ones it was cut off
from). ``org_id`` becomes nullable and is set to null when its organization is
deleted, so the connection survives for the others. Existing connections keep
covering exactly their one organization.

Revision ID: m7c9o1r3g5s2
Revises: r3p0b1k5m8c2
Create Date: 2026-12-14 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'm7c9o1r3g5s2'
down_revision: Union[str, None] = 'r3p0b1k5m8c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GRANT = 'mcp_oauth_grant'
GRANT_ORG = 'mcp_oauth_grant_org'
ORG_FK = 'mcp_oauth_grant_org_id_fkey'


def _replace_org_fk(ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    for fk in inspector.get_foreign_keys(GRANT):
        if fk['constrained_columns'] == ['org_id']:
            if (fk.get('options') or {}).get('ondelete', '').upper() == ondelete:
                return
            op.drop_constraint(fk['name'], GRANT, type_='foreignkey')
    op.create_foreign_key(ORG_FK, GRANT, 'organization', ['org_id'], ['id'], ondelete=ondelete)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {c['name'] for c in inspector.get_columns(GRANT)}

    if 'all_orgs' not in columns:
        op.add_column(GRANT, sa.Column('all_orgs', sa.Boolean(), nullable=False, server_default=sa.false()))
    if 'session_org_id' not in columns:
        op.add_column(GRANT, sa.Column('session_org_id', sa.Integer(), nullable=True))
    op.alter_column(GRANT, 'org_id', existing_type=sa.Integer(), nullable=True)
    _replace_org_fk('SET NULL')

    if not inspector.has_table(GRANT_ORG):
        op.create_table(
            GRANT_ORG,
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('grant_id', sa.Integer(), sa.ForeignKey(f'{GRANT}.id', ondelete='CASCADE'), nullable=False),
            sa.Column('org_id', sa.Integer(), sa.ForeignKey('organization.id', ondelete='CASCADE'), nullable=False),
            sa.Column('excluded', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.UniqueConstraint('grant_id', 'org_id', name='uq_mcp_oauth_grant_org'),
        )
        op.create_index('ix_mcp_oauth_grant_org_org_id', GRANT_ORG, ['org_id'])


def downgrade() -> None:
    # The old code knows one organization per connection: end what it cannot
    # represent rather than silently changing what a member agreed to.
    op.execute(
        f"DELETE FROM {GRANT} WHERE org_id IS NULL OR all_orgs "
        f"OR id IN (SELECT grant_id FROM {GRANT_ORG})"
    )
    op.drop_table(GRANT_ORG)
    _replace_org_fk('CASCADE')
    op.alter_column(GRANT, 'org_id', existing_type=sa.Integer(), nullable=False)
    op.drop_column(GRANT, 'session_org_id')
    op.drop_column(GRANT, 'all_orgs')
