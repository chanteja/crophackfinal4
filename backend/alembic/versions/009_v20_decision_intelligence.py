"""v20 decision intelligence: decision_records + outcome_records

Revision ID: 009
Revises: 008
Create Date: 2026-07-06
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '009'
down_revision = '008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'decision_records',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('farmer_id', UUID(as_uuid=True),
                  sa.ForeignKey('farmers.id'), nullable=True),
        sa.Column('farm_id', UUID(as_uuid=True),
                  sa.ForeignKey('farms.id'), nullable=True),
        sa.Column('decision_type', sa.String(30), server_default='irrigation'),
        sa.Column('action_key', sa.String(50), nullable=True),
        sa.Column('tier', sa.String(10), nullable=False),
        sa.Column('confidence', sa.Numeric(4, 3)),
        sa.Column('utility', sa.Float, nullable=True),
        sa.Column('ranking', sa.JSON, server_default='[]'),
        sa.Column('explanation', sa.JSON, server_default='{}'),
        sa.Column('governance', sa.JSON, server_default='{}'),
        sa.Column('engine_health', sa.JSON, server_default='[]'),
        sa.Column('state_snapshot', sa.JSON, server_default='{}'),
        sa.Column('predicted_yield_frac', sa.Float, nullable=True),
        sa.Column('predicted_disease_prob', sa.Float, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()')),
    )
    op.create_index('ix_decision_records_farmer_id', 'decision_records', ['farmer_id'])
    op.create_index('ix_decision_records_farm_id', 'decision_records', ['farm_id'])
    op.create_index('ix_decision_records_created_at', 'decision_records', ['created_at'])

    op.create_table(
        'outcome_records',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('decision_id', UUID(as_uuid=True),
                  sa.ForeignKey('decision_records.id'), nullable=False),
        sa.Column('action_followed', sa.Boolean, nullable=True),
        sa.Column('actual_yield_frac', sa.Float, nullable=True),
        sa.Column('disease_occurred', sa.Boolean, nullable=True),
        sa.Column('disease_observed', sa.String(100), nullable=True),
        sa.Column('actual_rain_mm', sa.Float, nullable=True),
        sa.Column('disease_brier', sa.Float, nullable=True),
        sa.Column('yield_abs_error', sa.Float, nullable=True),
        sa.Column('notes', sa.Text, nullable=True),
        sa.Column('reported_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()')),
    )
    op.create_index('ix_outcome_records_decision_id', 'outcome_records', ['decision_id'])


def downgrade() -> None:
    op.drop_table('outcome_records')
    op.drop_table('decision_records')
