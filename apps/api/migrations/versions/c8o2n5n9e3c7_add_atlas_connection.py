"""Atlas data connections

New table ``atlas_connection``: MCP servers an organization's admins connected
for Atlas and its agents.

Revision ID: c8o2n5n9e3c7
Revises: a6s9o2u4r7c1
Create Date: 2026-12-17 16:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8o2n5n9e3c7'
down_revision: Union[str, None] = 'a6s9o2u4r7c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tz(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _on(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.true())


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if 'atlas_connection' in tables:
        return
    op.create_table(
        'atlas_connection',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('connection_uuid', sa.String(), nullable=False),
        sa.Column('org_id', sa.Integer(), sa.ForeignKey('organization.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_by', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('config', sa.JSON(), nullable=True),
        sa.Column('secret', sa.Text(), nullable=True),
        _on('enabled'),
        _on('use_in_chat'),
        _on('use_in_agents'),
        _tz('last_checked_at'),
        sa.Column('last_error', sa.String(300), nullable=True),
        _tz('created_at', nullable=False),
        _tz('updated_at', nullable=False),
    )
    op.create_index('ix_atlas_connection_connection_uuid', 'atlas_connection', ['connection_uuid'], unique=True)
    op.create_index('ix_atlas_connection_org_id', 'atlas_connection', ['org_id'])


def downgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if 'atlas_connection' in tables:
        op.drop_table('atlas_connection')
