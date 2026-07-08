"""v31 enterprise control-plane: tenants, orgs, rbac, api keys, audit, billing, fleet

Revision ID: 016
Revises: 015
Create Date: 2026-07-07

Additive multi-tenant control-plane tables. Existing product tables and APIs are
untouched; enterprise enforcement is applied by an additive request middleware.
"""
from alembic import op
import sqlalchemy as sa

revision = '016'
down_revision = '015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('tenants',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('plan', sa.String(20), server_default='starter'),
        sa.Column('status', sa.String(16), server_default='active'),
        sa.Column('data_residency', sa.String(8), server_default='IN'),
        sa.Column('settings', sa.JSON, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')))

    op.create_table('organizations',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('tenant_id', sa.String(16), nullable=False),
        sa.Column('name', sa.String(120), nullable=False),
        sa.Column('parent_id', sa.String(16), nullable=True),
        sa.Column('kind', sa.String(16), server_default='org'),
        sa.Column('path', sa.Text))
    op.create_index('ix_organizations_tenant_id', 'organizations', ['tenant_id'])
    op.create_index('ix_org_tenant_path', 'organizations', ['tenant_id', 'path'])

    op.create_table('enterprise_users',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('tenant_id', sa.String(16), nullable=False),
        sa.Column('email', sa.String(160)),
        sa.Column('name', sa.String(120)))
    op.create_index('ix_enterprise_users_tenant_id', 'enterprise_users', ['tenant_id'])

    op.create_table('memberships',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('user_id', sa.String(16), nullable=False),
        sa.Column('org_id', sa.String(16), nullable=False),
        sa.Column('role', sa.String(20), nullable=False))
    op.create_index('ix_memberships_user_id', 'memberships', ['user_id'])
    op.create_index('ix_memberships_org_id', 'memberships', ['org_id'])

    op.create_table('api_keys',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('tenant_id', sa.String(16), nullable=False),
        sa.Column('key_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('label', sa.String(80)),
        sa.Column('plan', sa.String(20), server_default='starter'),
        sa.Column('scopes', sa.JSON, server_default='[]'),
        sa.Column('active', sa.Boolean, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')))
    op.create_index('ix_api_keys_tenant_id', 'api_keys', ['tenant_id'])
    op.create_index('ix_api_keys_key_hash', 'api_keys', ['key_hash'])

    op.create_table('audit_entries',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('tenant_id', sa.String(16), nullable=False),
        sa.Column('actor', sa.String(120)),
        sa.Column('action', sa.String(60)),
        sa.Column('resource', sa.String(120)),
        sa.Column('result', sa.String(16), server_default='success'),
        sa.Column('detail', sa.JSON, server_default='{}'),
        sa.Column('ts', sa.Float),
        sa.Column('prev_hash', sa.String(64)),
        sa.Column('hash', sa.String(64)))
    op.create_index('ix_audit_entries_tenant_id', 'audit_entries', ['tenant_id'])
    op.create_index('ix_audit_entries_action', 'audit_entries', ['action'])
    op.create_index('ix_audit_entries_ts', 'audit_entries', ['ts'])

    op.create_table('usage_records',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('tenant_id', sa.String(16), nullable=False),
        sa.Column('metric', sa.String(30)),
        sa.Column('quantity', sa.Float, server_default='1'),
        sa.Column('org_id', sa.String(16), nullable=True),
        sa.Column('ts', sa.Float))
    op.create_index('ix_usage_records_tenant_id', 'usage_records', ['tenant_id'])
    op.create_index('ix_usage_records_metric', 'usage_records', ['metric'])
    op.create_index('ix_usage_records_ts', 'usage_records', ['ts'])

    op.create_table('invoices',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('tenant_id', sa.String(16), nullable=False),
        sa.Column('period', sa.String(16)),
        sa.Column('line_items', sa.JSON, server_default='[]'),
        sa.Column('total', sa.Numeric(12, 2)),
        sa.Column('currency', sa.String(8), server_default='INR'),
        sa.Column('status', sa.String(16), server_default='draft'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')))
    op.create_index('ix_invoices_tenant_id', 'invoices', ['tenant_id'])

    op.create_table('fleet_nodes',
        sa.Column('id', sa.String(16), primary_key=True),
        sa.Column('tenant_id', sa.String(16), nullable=False),
        sa.Column('kind', sa.String(24)),
        sa.Column('name', sa.String(120)),
        sa.Column('status', sa.String(16), server_default='unknown'),
        sa.Column('org_id', sa.String(16), nullable=True),
        sa.Column('last_heartbeat', sa.Float, server_default='0'),
        sa.Column('meta', sa.JSON, server_default='{}'))
    op.create_index('ix_fleet_nodes_tenant_id', 'fleet_nodes', ['tenant_id'])
    op.create_index('ix_fleet_nodes_status', 'fleet_nodes', ['status'])


def downgrade() -> None:
    for t in ('fleet_nodes', 'invoices', 'usage_records', 'audit_entries',
              'api_keys', 'memberships', 'enterprise_users', 'organizations', 'tenants'):
        op.drop_table(t)
