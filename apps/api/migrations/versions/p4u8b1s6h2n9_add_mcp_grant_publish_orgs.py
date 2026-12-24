"""Let a member allow an AI app to publish without asking each time

``mcp_oauth_grant`` gains ``publish_org_ids``: the organizations where the
member turned that on. Existing connections keep asking.

Revision ID: p4u8b1s6h2n9
Revises: d7e1m0r3v0a1
Create Date: 2026-12-24 18:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'p4u8b1s6h2n9'
down_revision: Union[str, None] = 'd7e1m0r3v0a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GRANT = 'mcp_oauth_grant'


def upgrade() -> None:
    columns = {c['name'] for c in sa.inspect(op.get_bind()).get_columns(GRANT)}
    if 'publish_org_ids' not in columns:
        op.add_column(GRANT, sa.Column('publish_org_ids', sa.JSON(), nullable=False, server_default='[]'))


def downgrade() -> None:
    op.drop_column(GRANT, 'publish_org_ids')
