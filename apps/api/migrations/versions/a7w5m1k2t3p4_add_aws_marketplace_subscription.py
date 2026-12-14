"""AWS Marketplace subscriptions

Adds ``aws_marketplace_subscription``: one row per AWS Marketplace license, and
the organization it pays for once the buyer has picked one. A new table only;
nothing existing is touched.

Revision ID: a7w5m1k2t3p4
Revises: b7f3c1d9e2a4
Create Date: 2026-12-11 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7w5m1k2t3p4'
down_revision: Union[str, None] = 'b7f3c1d9e2a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if 'aws_marketplace_subscription' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'aws_marketplace_subscription',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('registration_id', sa.String(64), nullable=False, unique=True),
        sa.Column('registration_expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('product_code', sa.String(64), nullable=False),
        sa.Column('customer_aws_account_id', sa.String(32), nullable=False),
        sa.Column('license_arn', sa.String(255), nullable=True, unique=True),
        sa.Column('customer_identifier', sa.String(64), nullable=True),
        sa.Column(
            'org_id',
            sa.BigInteger(),
            sa.ForeignKey('organization.id', ondelete='SET NULL'),
            nullable=True,
        ),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('dimension', sa.String(64), nullable=True),
        sa.Column('plan', sa.String(32), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('linked_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        'ix_aws_marketplace_subscription_org_id', 'aws_marketplace_subscription', ['org_id']
    )
    op.create_index(
        'ix_aws_marketplace_subscription_account',
        'aws_marketplace_subscription',
        ['customer_aws_account_id'],
    )
    op.create_index(
        'uq_aws_marketplace_subscription_active_org',
        'aws_marketplace_subscription',
        ['org_id'],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    if 'aws_marketplace_subscription' in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table('aws_marketplace_subscription')
