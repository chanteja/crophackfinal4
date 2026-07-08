"""v24 multi-agent decision log

Revision ID: 013
Revises: 012
Create Date: 2026-07-07
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '013'
down_revision = '012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'agent_decisions',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('farm_id', sa.String(64), nullable=False),
        sa.Column('primary_action', sa.String(50), nullable=True),
        sa.Column('confidence', sa.Float, server_default='0'),
        sa.Column('decisions', sa.JSON, server_default='{}'),
        sa.Column('advisories', sa.JSON, server_default='{}'),
        sa.Column('dissent', sa.JSON, server_default='[]'),
        sa.Column('contributors', sa.JSON, server_default='[]'),
        sa.Column('explanation', sa.JSON, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_agent_decisions_farm_id', 'agent_decisions', ['farm_id'])
    op.create_index('ix_agent_decisions_created_at', 'agent_decisions', ['created_at'])


def downgrade() -> None:
    op.drop_table('agent_decisions')
