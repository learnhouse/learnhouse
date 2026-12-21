"""Atlas scheduled agents: sources

New table ``atlas_agent_source`` (pages, feeds, web searches and MCP servers a
scheduled agent works from) and three columns on ``atlas_scheduled_agent``:
``only_when_changed`` (skip runs with nothing new), ``notes`` (what the agent
remembers between runs) and ``avatar`` (the character it looks like).

Revision ID: a6s9o2u4r7c1
Revises: m7c9o1r3g5s2
Create Date: 2026-12-17 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a6s9o2u4r7c1'
down_revision: Union[str, None] = 'm7c9o1r3g5s2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tz(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())

    if 'atlas_scheduled_agent' in tables:
        columns = {c['name'] for c in inspector.get_columns('atlas_scheduled_agent')}
        if 'only_when_changed' not in columns:
            op.add_column('atlas_scheduled_agent',
                          sa.Column('only_when_changed', sa.Boolean(), nullable=False, server_default=sa.false()))
        if 'notes' not in columns:
            op.add_column('atlas_scheduled_agent', sa.Column('notes', sa.Text(), nullable=False, server_default=''))
        if 'avatar' not in columns:
            op.add_column('atlas_scheduled_agent', sa.Column('avatar', sa.String(20), nullable=True))

    if 'atlas_agent_source' not in tables:
        op.create_table(
            'atlas_agent_source',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('source_uuid', sa.String(), nullable=False),
            sa.Column('agent_id', sa.Integer(), sa.ForeignKey('atlas_scheduled_agent.id', ondelete='CASCADE'),
                      nullable=False),
            sa.Column('org_id', sa.Integer(), sa.ForeignKey('organization.id', ondelete='CASCADE'), nullable=False),
            sa.Column('kind', sa.String(16), nullable=False),
            sa.Column('name', sa.String(120), nullable=False),
            sa.Column('config', sa.JSON(), nullable=True),
            sa.Column('secret', sa.Text(), nullable=True),
            sa.Column('last_hash', sa.String(64), nullable=True),
            sa.Column('last_snapshot', sa.Text(), nullable=True),
            sa.Column('seen_items', sa.JSON(), nullable=True),
            _tz('last_checked_at'),
            _tz('last_changed_at'),
            sa.Column('last_error', sa.String(300), nullable=True),
            _tz('created_at', nullable=False),
            _tz('updated_at', nullable=False),
        )
        op.create_index('ix_atlas_agent_source_source_uuid', 'atlas_agent_source', ['source_uuid'], unique=True)
        op.create_index('ix_atlas_agent_source_agent_id', 'atlas_agent_source', ['agent_id'])
        op.create_index('ix_atlas_agent_source_org_id', 'atlas_agent_source', ['org_id'])


def downgrade() -> None:
    op.drop_table('atlas_agent_source')
    op.drop_column('atlas_scheduled_agent', 'avatar')
    op.drop_column('atlas_scheduled_agent', 'notes')
    op.drop_column('atlas_scheduled_agent', 'only_when_changed')
