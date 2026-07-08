"""v30 explanation records: self-contained, model-independent explanations

Revision ID: 015
Revises: 014
Create Date: 2026-07-07

Each row is a full serialised Explanation (schema_version + model provenance +
all fields), so it remains valid and renderable after the model that produced it
is replaced.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '015'
down_revision = '014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'explanation_records',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('explanation_id', sa.String(40), nullable=False, unique=True),
        sa.Column('decision_id', sa.String(40), nullable=True),
        sa.Column('schema_version', sa.String(10), nullable=False),
        sa.Column('model_name', sa.String(60)),
        sa.Column('model_version', sa.String(20)),
        sa.Column('recommendation', sa.String(60), nullable=True),
        sa.Column('confidence', sa.Float, nullable=True),
        sa.Column('payload', sa.JSON, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_explanation_records_explanation_id', 'explanation_records', ['explanation_id'])
    op.create_index('ix_explanation_records_decision_id', 'explanation_records', ['decision_id'])
    op.create_index('ix_explanation_records_created_at', 'explanation_records', ['created_at'])


def downgrade() -> None:
    op.drop_table('explanation_records')
