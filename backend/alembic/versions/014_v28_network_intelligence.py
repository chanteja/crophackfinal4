"""v28 network intelligence: anonymized contributions, outbreaks, knowledge

Revision ID: 014
Revises: 013
Create Date: 2026-07-07

Privacy note: network_contributions stores an anonymized salted token and a
coarse grid cell only — never a farmer id or precise GPS. The anonymization
happens at ingest (network/privacy.py), so the database never holds identity.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '014'
down_revision = '013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'network_contributions',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('token', sa.String(32)),
        sa.Column('cell', sa.String(24)),
        sa.Column('crop', sa.String(40)),
        sa.Column('signal_type', sa.String(20)),
        sa.Column('value', sa.Float, nullable=True),
        sa.Column('payload', sa.JSON, server_default='{}'),
        sa.Column('ts', sa.Float),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_network_contributions_token', 'network_contributions', ['token'])
    op.create_index('ix_network_contributions_cell', 'network_contributions', ['cell'])
    op.create_index('ix_network_contributions_crop', 'network_contributions', ['crop'])
    op.create_index('ix_network_contributions_signal_type', 'network_contributions', ['signal_type'])
    op.create_index('ix_network_contributions_ts', 'network_contributions', ['ts'])
    op.create_index('ix_network_contrib_cell_crop', 'network_contributions', ['cell', 'crop'])

    op.create_table(
        'outbreak_events',
        sa.Column('id', sa.String(12), primary_key=True),
        sa.Column('cell', sa.String(24)),
        sa.Column('crop', sa.String(40)),
        sa.Column('disease', sa.String(80)),
        sa.Column('severity', sa.Float),
        sa.Column('n_reports', sa.Integer),
        sa.Column('rate', sa.Float),
        sa.Column('baseline', sa.Float),
        sa.Column('confidence', sa.Float),
        sa.Column('detected_at', sa.Float),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_outbreak_events_cell', 'outbreak_events', ['cell'])
    op.create_index('ix_outbreak_events_detected_at', 'outbreak_events', ['detected_at'])

    op.create_table(
        'network_knowledge',
        sa.Column('id', sa.String(12), primary_key=True),
        sa.Column('topic', sa.String(80)),
        sa.Column('origin_cell', sa.String(24)),
        sa.Column('crop', sa.String(40)),
        sa.Column('content', sa.JSON, server_default='{}'),
        sa.Column('evidence_n', sa.Integer, server_default='0'),
        sa.Column('validated', sa.Boolean, server_default=sa.text('false')),
        sa.Column('diffused_to', sa.JSON, server_default='[]'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_network_knowledge_topic', 'network_knowledge', ['topic'])


def downgrade() -> None:
    op.drop_table('network_knowledge')
    op.drop_table('outbreak_events')
    op.drop_table('network_contributions')
