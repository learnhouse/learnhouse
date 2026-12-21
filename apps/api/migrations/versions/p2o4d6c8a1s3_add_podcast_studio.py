"""Podcast studio: a show's hosts and an episode's script

Adds ``podcast_studio_show`` (hosts, speaking style, language) and
``podcast_episode_script`` (the script behind an episode's audio and the
version before it). Both rows go with their podcast or episode.

Checks the live schema first: part of the production schema came from
``create_all``, so the tables may already exist.

Revision ID: p2o4d6c8a1s3
Revises: s1u9h1s7o4r2
Create Date: 2026-12-21 12:30:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'p2o4d6c8a1s3'
down_revision: Union[str, None] = 's1u9h1s7o4r2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SHOW = 'podcast_studio_show'
SCRIPT = 'podcast_episode_script'


def _org_id() -> sa.Column:
    return sa.Column('org_id', sa.Integer(), sa.ForeignKey('organization.id', ondelete='CASCADE'), nullable=False)


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(SHOW):
        op.create_table(
            SHOW,
            sa.Column('podcast_id', sa.Integer(), sa.ForeignKey('podcast.id', ondelete='CASCADE'),
                      primary_key=True, autoincrement=False, nullable=False),
            _org_id(),
            sa.Column('data', sa.JSON(), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        )
    if not inspector.has_table(SCRIPT):
        op.create_table(
            SCRIPT,
            sa.Column('episode_id', sa.Integer(), sa.ForeignKey('podcastepisode.id', ondelete='CASCADE'),
                      primary_key=True, autoincrement=False, nullable=False),
            _org_id(),
            sa.Column('data', sa.JSON(), nullable=False),
            sa.Column('previous', sa.JSON(), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        )
    for table in (SHOW, SCRIPT):
        indexes = {ix['name'] for ix in sa.inspect(op.get_bind()).get_indexes(table)}
        if f'ix_{table}_org_id' not in indexes:
            op.create_index(f'ix_{table}_org_id', table, ['org_id'])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table in (SCRIPT, SHOW):
        if inspector.has_table(table):
            op.drop_table(table)
