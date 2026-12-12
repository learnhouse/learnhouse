"""Content reports and user blocks

Adds ``content_report`` (a member's report of a discussion, reply, message or
person, with a text snapshot for the org's admins to review) and
``user_block`` (one person blocking another). New tables and their indexes
only; nothing existing is touched.

Revision ID: r3p0b1k5m8c2
Revises: a7w5m1k2t3p4
Create Date: 2026-12-11 12:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'r3p0b1k5m8c2'
down_revision: Union[str, None] = 'a7w5m1k2t3p4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())

    if 'content_report' not in tables:
        op.create_table(
            'content_report',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('report_uuid', sa.String(100), nullable=False),
            sa.Column('org_id', sa.BigInteger(), sa.ForeignKey('organization.id', ondelete='CASCADE'), nullable=False),
            sa.Column('reporter_user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
            sa.Column('target_type', sa.String(20), nullable=False),
            sa.Column('target_uuid', sa.String(100), nullable=False),
            sa.Column('target_user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
            sa.Column('reason', sa.String(20), nullable=False),
            sa.Column('details', sa.Text(), nullable=True),
            sa.Column('content_snapshot', sa.Text(), nullable=True),
            sa.Column('context', sa.JSON(), nullable=True),
            sa.Column('status', sa.String(20), nullable=False, server_default='open'),
            sa.Column('resolution_note', sa.Text(), nullable=True),
            sa.Column('resolved_by_user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
            sa.Column('resolved_at', sa.String(), nullable=True),
            sa.Column('creation_date', sa.String(), nullable=False, server_default=''),
        )
        op.create_index('ix_content_report_report_uuid', 'content_report', ['report_uuid'], unique=True)
        op.create_index('ix_content_report_org_status', 'content_report', ['org_id', 'status'])
        op.create_index('ix_content_report_target', 'content_report', ['target_type', 'target_uuid'])

    if 'user_block' not in tables:
        op.create_table(
            'user_block',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('blocker_user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
            sa.Column('blocked_user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
            sa.Column('creation_date', sa.String(), nullable=False, server_default=''),
            sa.UniqueConstraint('blocker_user_id', 'blocked_user_id', name='uq_user_block_pair'),
        )
        op.create_index('ix_user_block_blocker_user_id', 'user_block', ['blocker_user_id'])
        op.create_index('ix_user_block_blocked_user_id', 'user_block', ['blocked_user_id'])


def downgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for name in ('user_block', 'content_report'):
        if name in tables:
            op.drop_table(name)
