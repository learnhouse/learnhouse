"""Listening tracks: audio beside a lesson

Adds ``listening_track``: an audio lesson made from an activity, or a podcast
episode linked to it. Rows go with their activity or episode.

Checks the live schema first: part of the production schema came from
``create_all``, so the table may already exist.

Revision ID: l3i5s7t9e1n4
Revises: p2o4d6c8a1s3
Create Date: 2026-12-21 16:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'l3i5s7t9e1n4'
down_revision: Union[str, None] = 'p2o4d6c8a1s3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = 'listening_track'


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table(TABLE):
        op.create_table(
            TABLE,
            sa.Column('id', sa.Integer(), primary_key=True, nullable=False),
            sa.Column('track_uuid', sa.String(64), nullable=False),
            sa.Column('org_id', sa.Integer(), sa.ForeignKey('organization.id', ondelete='CASCADE'), nullable=False),
            sa.Column('activity_id', sa.Integer(), sa.ForeignKey('activity.id', ondelete='CASCADE'), nullable=False),
            sa.Column('episode_id', sa.Integer(), sa.ForeignKey('podcastepisode.id', ondelete='CASCADE'), nullable=True),
            sa.Column('style', sa.String(20), nullable=False),
            sa.Column('published', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('data', sa.JSON(), nullable=False),
            sa.Column('previous', sa.JSON(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        )
    indexes = {ix['name'] for ix in sa.inspect(op.get_bind()).get_indexes(TABLE)}
    if f'ix_{TABLE}_track_uuid' not in indexes:
        op.create_index(f'ix_{TABLE}_track_uuid', TABLE, ['track_uuid'], unique=True)
    for column in ('org_id', 'activity_id', 'episode_id'):
        if f'ix_{TABLE}_{column}' not in indexes:
            op.create_index(f'ix_{TABLE}_{column}', TABLE, [column])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table(TABLE):
        op.drop_table(TABLE)
