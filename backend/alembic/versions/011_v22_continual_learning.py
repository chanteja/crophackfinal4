"""v22 continuous self-improvement: model versions, continual state, eval, drift

Revision ID: 011
Revises: 010
Create Date: 2026-07-07

Durable backing for the continual-learning layer: a model registry (rollback),
generic online-learning state blobs, evaluation records, and drift reports.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '011'
down_revision = '010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'model_versions',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('version', sa.Integer, nullable=False, unique=True),
        sa.Column('status', sa.String(16), server_default='candidate'),
        sa.Column('artifact', sa.JSON, server_default='{}'),
        sa.Column('metrics', sa.JSON, server_default='{}'),
        sa.Column('parent', sa.Integer, nullable=True),
        sa.Column('notes', sa.Text, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_model_versions_version', 'model_versions', ['version'])
    op.create_index('ix_model_versions_created_at', 'model_versions', ['created_at'])

    op.create_table(
        'continual_state',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('key', sa.String(60), nullable=False, unique=True),
        sa.Column('payload', sa.JSON, server_default='{}'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_continual_state_key', 'continual_state', ['key'])

    op.create_table(
        'evaluation_records',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('metrics', sa.JSON, server_default='{}'),
        sa.Column('model_version', sa.Integer, nullable=True),
        sa.Column('n', sa.Integer, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_evaluation_records_model_version', 'evaluation_records', ['model_version'])
    op.create_index('ix_evaluation_records_created_at', 'evaluation_records', ['created_at'])

    op.create_table(
        'drift_reports',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('score', sa.Float, server_default='0'),
        sa.Column('threshold', sa.Float, server_default='0'),
        sa.Column('drifted', sa.Boolean, server_default=sa.text('false')),
        sa.Column('detail', sa.JSON, server_default='{}'),
        sa.Column('model_version', sa.Integer, nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_drift_reports_kind', 'drift_reports', ['kind'])
    op.create_index('ix_drift_reports_drifted', 'drift_reports', ['drifted'])
    op.create_index('ix_drift_reports_created_at', 'drift_reports', ['created_at'])


def downgrade() -> None:
    op.drop_table('drift_reports')
    op.drop_table('evaluation_records')
    op.drop_table('continual_state')
    op.drop_table('model_versions')
