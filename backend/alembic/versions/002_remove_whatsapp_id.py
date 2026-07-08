"""Remove whatsapp_id column from farmers table

Revision ID: 002_remove_whatsapp_id
Revises: 001_initial
Create Date: 2026-04-11

Apply this migration on any database that was previously running v4.
New installations use 001_initial which never includes whatsapp_id.
"""
from alembic import op
import sqlalchemy as sa

revision = '002_remove_whatsapp_id'
down_revision = '001_initial'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop unique index first, then column
    op.drop_index('ix_farmers_whatsapp_id', table_name='farmers', if_exists=True)
    
    # Check if column exists before dropping
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = [c['name'] for c in inspector.get_columns('farmers')]
    if 'whatsapp_id' in columns:
        op.drop_column('farmers', 'whatsapp_id')


def downgrade() -> None:
    # Restore column (data is not recoverable — downgrade is for schema rollback only)
    op.add_column('farmers', sa.Column('whatsapp_id', sa.String(50), nullable=True))
    op.create_index('ix_farmers_whatsapp_id', 'farmers', ['whatsapp_id'], unique=True)
