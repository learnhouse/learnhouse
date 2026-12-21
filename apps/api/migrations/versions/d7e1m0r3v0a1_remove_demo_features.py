"""Remove the live demo: shared demo org and per-prospect demo instances

Drops the tables c7d8e9f0a1b2 and e2d9f4a7b1c6 added: ``demo_entity``, ``demo_state``, ``demo_instance_state``,
``demo_instance_link``, ``demo_instance_link_use``, ``demo_instance_event``
and ``platform_demo``.

``organization.is_demo`` stays for now, with a default: servers of the release
before this one still read it while a deploy replaces them. Nothing uses it any
more; a later release can drop it.

The organization the flag marks is deleted: first every
membership (so no visitor keeps access to it, even if the org row itself
cannot be removed), then the org, whose content goes with it through the
foreign-key cascades. The seeded fake students (``signup_method = 'demo'`` or
an address on ``demo.example.com``) are deleted too. Each delete runs in a
savepoint, so a row held by a constraint is reported and left in place rather
than failing the upgrade.

Every step checks the live schema first: part of the production schema came
from ``create_all``, so a table or column may never have existed.

Revision ID: d7e1m0r3v0a1
Revises: m7c9o1r3g5s2
Create Date: 2026-12-18 12:00:00.000000
"""
import logging
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel  # noqa: F401


# revision identifiers, used by Alembic.
revision: str = 'd7e1m0r3v0a1'
down_revision: Union[str, None] = 'm7c9o1r3g5s2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

DEMO_TABLES = (
    # Children before parents: demo_instance_link_use references demo_instance_link.
    'platform_demo',
    'demo_instance_event',
    'demo_instance_link_use',
    'demo_instance_link',
    'demo_instance_state',
    'demo_state',
    'demo_entity',
)


def _try(bind, label: str, statement: str, params: dict | None = None) -> None:
    """Run one delete in a savepoint; a failure is logged, not raised."""
    try:
        with bind.begin_nested():
            bind.execute(sa.text(statement), params or {})
    except Exception as exc:  # noqa: BLE001
        logger.warning("Demo removal: could not %s (%s); left in place.", label, exc)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    org_columns = (
        {col['name'] for col in inspector.get_columns('organization')}
        if 'organization' in tables else set()
    )

    # 1. The shared demo organization, while the flag still identifies it.
    if 'is_demo' in org_columns:
        demo_org_ids = [
            row[0]
            for row in bind.execute(
                sa.text("SELECT id FROM organization WHERE is_demo IS TRUE")
            ).fetchall()
        ]
        for org_id in demo_org_ids:
            if 'userorganization' in tables:
                _try(
                    bind,
                    f"remove the memberships of demo org {org_id}",
                    "DELETE FROM userorganization WHERE org_id = :org_id",
                    {"org_id": org_id},
                )
            _try(
                bind,
                f"delete demo org {org_id}",
                "DELETE FROM organization WHERE id = :org_id",
                {"org_id": org_id},
            )

    # 2. The fake students it was seeded with.
    if 'user' in tables:
        _try(
            bind,
            "delete the demo's seeded users",
            'DELETE FROM "user" WHERE signup_method = :method '
            "OR lower(email) LIKE :domain",
            {"method": "demo", "domain": "%@demo.example.com"},
        )

    # 3. New organizations no longer set the flag, and the demo tables go.
    # Both lock ``organization`` and ``user`` against reads (the tables
    # reference them), so the app runs them after its migrations commit.
    statements = [f'DROP TABLE IF EXISTS {table}' for table in DEMO_TABLES if table in tables]
    if 'is_demo' in org_columns:
        statements.insert(0, 'ALTER TABLE organization ALTER COLUMN is_demo SET DEFAULT false')
    after_commit = op.get_context().config.attributes.get("after_commit")
    if after_commit is not None:
        after_commit.extend(statements)
    else:
        for statement in statements:
            op.execute(statement)


def _ts(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def _s(name: str, length: int, default: str = '') -> sa.Column:
    return sa.Column(name, sa.String(length), nullable=False, server_default=default)


def downgrade() -> None:
    """Recreate the schema, empty. The deleted demo data does not come back."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if 'organization' in tables:
        columns = {col['name'] for col in inspector.get_columns('organization')}
        if 'is_demo' not in columns:
            op.add_column(
                'organization',
                sa.Column('is_demo', sa.Boolean(), nullable=False, server_default=sa.false()),
            )
        indexes = {ix['name'] for ix in inspector.get_indexes('organization')}
        if 'ix_organization_is_demo' not in indexes:
            op.create_index('ix_organization_is_demo', 'organization', ['is_demo'])

    if 'demo_entity' not in tables:
        op.create_table(
            'demo_entity',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('bundle_key', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('entity_id', sa.Integer(), nullable=False),
            sa.Column('entity_uuid', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=False),
            sa.Column('creation_date', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('update_date', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.ForeignKeyConstraint(['org_id'], ['organization.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('kind', 'bundle_key', name='uq_demo_entity_kind_key'),
        )
        op.create_index('ix_demo_entity_kind', 'demo_entity', ['kind'])
        op.create_index('ix_demo_entity_uuid', 'demo_entity', ['entity_uuid'])
        op.create_index('ix_demo_entity_org_id', 'demo_entity', ['org_id'])

    if 'demo_state' not in tables:
        op.create_table(
            'demo_state',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('org_id', sa.Integer(), nullable=True),
            sa.Column('state', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('bundle_version', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('content_epoch', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('last_refresh_at', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('last_provision_at', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('last_step', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('last_error', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
            sa.Column('stats', sa.JSON(), nullable=True),
            sa.Column('creation_date', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column('update_date', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.ForeignKeyConstraint(['org_id'], ['organization.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
        )

    if 'demo_instance_state' not in tables:
        op.create_table(
            'demo_instance_state',
            sa.Column('id', sa.Integer(), primary_key=True),
            _s('instance_id', 64),
            _s('status', 20, 'active'),
            _ts('expires_at'),
            _ts('closed_at'),
            sa.Column('closed_reason', sa.String(300), nullable=True),
            _ts('sessions_valid_after'),
            sa.Column('org_id', sa.Integer(), sa.ForeignKey('organization.id', ondelete='SET NULL'), nullable=True),
            _s('prospect_name', 200),
            _s('prospect_email', 320),
            _s('company', 200),
            _s('owner_name', 200),
            _s('owner_email', 320),
            _s('cta_url', 500),
            sa.Column('extensions', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('settings', sa.JSON(), nullable=False),
            _ts('created_at'),
            _ts('updated_at'),
        )
    if 'demo_instance_link' not in tables:
        op.create_table(
            'demo_instance_link',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('link_uuid', sa.String(64), nullable=False),
            _s('label', 200),
            _s('email', 320),
            _s('name', 200),
            _s('role', 20, 'admin'),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
            sa.Column('max_uses', sa.Integer(), nullable=False, server_default='5'),
            sa.Column('use_count', sa.Integer(), nullable=False, server_default='0'),
            _ts('expires_at'),
            _ts('revoked_at'),
            _ts('last_used_at'),
            _ts('created_at'),
        )
        op.create_index('ix_demo_instance_link_link_uuid', 'demo_instance_link', ['link_uuid'], unique=True)
    if 'demo_instance_link_use' not in tables:
        op.create_table(
            'demo_instance_link_use',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('link_id', sa.Integer(), sa.ForeignKey('demo_instance_link.id', ondelete='CASCADE'), nullable=True),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
            sa.Column('at', sa.DateTime(timezone=True), nullable=True),
            _s('outcome', 30),
            _s('ip', 64),
            _s('user_agent', 300),
        )
        op.create_index('ix_demo_instance_link_use_link_id', 'demo_instance_link_use', ['link_id'])
        op.create_index('ix_demo_instance_link_use_at', 'demo_instance_link_use', ['at'])
    if 'demo_instance_event' not in tables:
        op.create_table(
            'demo_instance_event',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
            _s('session_key', 64),
            _s('kind', 20),
            _s('area', 40),
            _s('feature', 60),
            _s('action', 80),
            _s('path', 300),
            _s('method', 8),
            sa.Column('status', sa.Integer(), nullable=False, server_default='0'),
            _s('device', 20),
            sa.Column('duration_ms', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('properties', sa.JSON(), nullable=False),
        )
        for col in ('at', 'user_id', 'session_key', 'kind', 'feature'):
            op.create_index(f'ix_demo_instance_event_{col}', 'demo_instance_event', [col])
    if 'platform_demo' not in tables:
        op.create_table(
            'platform_demo',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('demo_uuid', sa.String(64), nullable=False),
            _s('company', 200),
            _s('prospect_name', 200),
            _s('prospect_email', 320),
            _s('slug', 80),
            _s('instance_url', 500),
            sa.Column('control_key_enc', sa.Text(), nullable=False, server_default=''),
            sa.Column('owner_user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
            sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True),
            _s('status', 20, 'active'),
            _ts('expires_at'),
            sa.Column('notes', sa.Text(), nullable=False, server_default=''),
            sa.Column('last_snapshot', sa.JSON(), nullable=False),
            _ts('last_synced_at'),
            _s('last_error', 500),
            _ts('last_link_at'),
            _ts('created_at'),
            _ts('updated_at'),
        )
        op.create_index('ix_platform_demo_demo_uuid', 'platform_demo', ['demo_uuid'], unique=True)
