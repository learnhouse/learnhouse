"""Platform console: restorable backups taken before a forced org deletion

New table ``platform_org_backup``: where each archive is, what it holds and
when it expires. Additive only.

Revision ID: b7f3c1d9e2a4
Revises: x4p1a2s3t4m5
Create Date: 2026-12-08 16:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7f3c1d9e2a4'
down_revision: Union[str, None] = 'x4p1a2s3t4m5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tz(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    if 'platform_org_backup' in set(sa.inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        'platform_org_backup',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('backup_uuid', sa.String(64), nullable=False),
        sa.Column('org_id', sa.Integer(), nullable=False),
        sa.Column('org_uuid', sa.String(100), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('slug', sa.String(255), nullable=False),
        sa.Column('storage', sa.String(16), nullable=False),
        sa.Column('location', sa.String(500), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('row_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('table_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('reason', sa.String(300), nullable=True),
        sa.Column('created_by', sa.String(100), nullable=True),
        _tz('created_at', nullable=False),
        _tz('expires_at', nullable=False),
        sa.Column('status', sa.String(16), nullable=False, server_default='kept'),
        _tz('restored_at'),
        sa.Column('restored_by', sa.String(100), nullable=True),
        _tz('expired_at'),
    )
    op.create_index('ix_platform_org_backup_backup_uuid', 'platform_org_backup', ['backup_uuid'], unique=True)
    op.create_index('ix_platform_org_backup_org_id', 'platform_org_backup', ['org_id'])
    op.create_index('ix_platform_org_backup_expires_at', 'platform_org_backup', ['expires_at'])
    op.create_index('ix_platform_org_backup_status', 'platform_org_backup', ['status'])


def downgrade() -> None:
    op.drop_table('platform_org_backup')
