"""Atlas chat history: folders, course links, search and sharing

Seven tables: ``atlas_chat_folder``, ``atlas_chat``, ``atlas_chat_transcript``,
``atlas_chat_course``, ``atlas_chat_share``, ``atlas_chat_share_member`` and
``atlas_chat_pin``.
Nothing existing changes; chats already in Redis are copied over the next time
their owner opens Atlas.

Revision ID: h9i3s5t7o1r2
Revises: c8o2n5n9e3c7
Create Date: 2026-12-17 17:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'h9i3s5t7o1r2'
down_revision: Union[str, None] = 'c8o2n5n9e3c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tz(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _fk(name: str, target: str, nullable: bool = False, ondelete: str = 'CASCADE') -> sa.Column:
    return sa.Column(name, sa.Integer(), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())

    if 'atlas_chat_folder' not in tables:
        op.create_table(
            'atlas_chat_folder',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('folder_uuid', sa.String(), nullable=False),
            _fk('org_id', 'organization.id'),
            _fk('user_id', 'user.id'),
            sa.Column('name', sa.String(80), nullable=False),
            sa.Column('color', sa.String(20), nullable=False, server_default='violet'),
            sa.Column('icon', sa.String(30), nullable=True),
            sa.Column('instructions', sa.Text(), nullable=False, server_default=''),
            sa.Column('course_uuid', sa.String(80), nullable=True),
            sa.Column('position', sa.Integer(), nullable=False, server_default='0'),
            _tz('created_at'),
            _tz('updated_at'),
        )
        op.create_index('ix_atlas_chat_folder_folder_uuid', 'atlas_chat_folder', ['folder_uuid'], unique=True)
        op.create_index('ix_atlas_chat_folder_org_id', 'atlas_chat_folder', ['org_id'])
        op.create_index('ix_atlas_chat_folder_user_id', 'atlas_chat_folder', ['user_id'])

    if 'atlas_chat' not in tables:
        op.create_table(
            'atlas_chat',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('aichat_uuid', sa.String(80), nullable=False),
            _fk('org_id', 'organization.id'),
            _fk('user_id', 'user.id'),
            sa.Column('title', sa.String(200), nullable=False, server_default=''),
            sa.Column('surface', sa.String(30), nullable=True),
            sa.Column('favorite', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('favorite_position', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('archived', sa.Boolean(), nullable=False, server_default=sa.false()),
            _fk('folder_id', 'atlas_chat_folder.id', nullable=True, ondelete='SET NULL'),
            sa.Column('origin', sa.JSON(), nullable=True),
            sa.Column('meta_stamp', sa.Float(), nullable=False, server_default='0'),
            sa.Column('transcript_stamp', sa.Float(), nullable=False, server_default='0'),
            _tz('created_at'),
            _tz('updated_at'),
        )
        op.create_index('ix_atlas_chat_aichat_uuid', 'atlas_chat', ['aichat_uuid'], unique=True)
        op.create_index('ix_atlas_chat_org_id', 'atlas_chat', ['org_id'])
        op.create_index('ix_atlas_chat_user_id', 'atlas_chat', ['user_id'])
        op.create_index('ix_atlas_chat_folder_id', 'atlas_chat', ['folder_id'])
        op.create_index('ix_atlas_chat_updated_at', 'atlas_chat', ['updated_at'])

    if 'atlas_chat_transcript' not in tables:
        op.create_table(
            'atlas_chat_transcript',
            sa.Column('chat_id', sa.Integer(), sa.ForeignKey('atlas_chat.id', ondelete='CASCADE'),
                      primary_key=True, autoincrement=False),
            sa.Column('messages', sa.Text(), nullable=False, server_default=''),
            sa.Column('entries', sa.JSON(), nullable=True),
            sa.Column('search_text', sa.Text(), nullable=False, server_default=''),
        )

    if 'atlas_chat_course' not in tables:
        op.create_table(
            'atlas_chat_course',
            sa.Column('id', sa.Integer(), primary_key=True),
            _fk('chat_id', 'atlas_chat.id'),
            sa.Column('course_uuid', sa.String(80), nullable=False),
            sa.UniqueConstraint('chat_id', 'course_uuid', name='uq_atlas_chat_course'),
        )
        op.create_index('ix_atlas_chat_course_chat_id', 'atlas_chat_course', ['chat_id'])
        op.create_index('ix_atlas_chat_course_course_uuid', 'atlas_chat_course', ['course_uuid'])

    if 'atlas_chat_share' not in tables:
        op.create_table(
            'atlas_chat_share',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('share_uuid', sa.String(), nullable=False),
            sa.Column('chat_id', sa.Integer(), sa.ForeignKey('atlas_chat.id', ondelete='CASCADE'),
                      nullable=False, unique=True),
            _fk('org_id', 'organization.id'),
            _fk('user_id', 'user.id'),
            sa.Column('audience', sa.String(16), nullable=False),
            sa.Column('include_data', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('title', sa.String(200), nullable=False, server_default=''),
            sa.Column('snapshot', sa.JSON(), nullable=True),
            _tz('created_at'),
            _tz('snapshot_at'),
        )
        op.create_index('ix_atlas_chat_share_share_uuid', 'atlas_chat_share', ['share_uuid'], unique=True)
        op.create_index('ix_atlas_chat_share_org_id', 'atlas_chat_share', ['org_id'])
        op.create_index('ix_atlas_chat_share_user_id', 'atlas_chat_share', ['user_id'])
        op.create_index('ix_atlas_chat_share_snapshot_at', 'atlas_chat_share', ['snapshot_at'])

    if 'atlas_chat_share_member' not in tables:
        op.create_table(
            'atlas_chat_share_member',
            sa.Column('id', sa.Integer(), primary_key=True),
            _fk('share_id', 'atlas_chat_share.id'),
            _fk('user_id', 'user.id'),
            sa.UniqueConstraint('share_id', 'user_id', name='uq_atlas_chat_share_member'),
        )
        op.create_index('ix_atlas_chat_share_member_share_id', 'atlas_chat_share_member', ['share_id'])
        op.create_index('ix_atlas_chat_share_member_user_id', 'atlas_chat_share_member', ['user_id'])

    if 'atlas_chat_pin' not in tables:
        op.create_table(
            'atlas_chat_pin',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('pin_uuid', sa.String(), nullable=False),
            _fk('chat_id', 'atlas_chat.id'),
            _fk('org_id', 'organization.id'),
            _fk('user_id', 'user.id'),
            sa.Column('turn_key', sa.String(64), nullable=False),
            sa.Column('question', sa.Text(), nullable=False, server_default=''),
            sa.Column('text', sa.Text(), nullable=False, server_default=''),
            _tz('created_at'),
            sa.UniqueConstraint('chat_id', 'turn_key', name='uq_atlas_chat_pin'),
        )
        op.create_index('ix_atlas_chat_pin_pin_uuid', 'atlas_chat_pin', ['pin_uuid'], unique=True)
        op.create_index('ix_atlas_chat_pin_chat_id', 'atlas_chat_pin', ['chat_id'])
        op.create_index('ix_atlas_chat_pin_org_id', 'atlas_chat_pin', ['org_id'])
        op.create_index('ix_atlas_chat_pin_user_id', 'atlas_chat_pin', ['user_id'])
        op.create_index('ix_atlas_chat_pin_created_at', 'atlas_chat_pin', ['created_at'])


def downgrade() -> None:
    for table in ('atlas_chat_pin', 'atlas_chat_share_member', 'atlas_chat_share', 'atlas_chat_course',
                  'atlas_chat_transcript', 'atlas_chat', 'atlas_chat_folder'):
        op.drop_table(table)
