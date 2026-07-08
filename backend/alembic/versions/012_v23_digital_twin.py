"""v23 real-time digital twin: bitemporal event log + state snapshots

Revision ID: 012
Revises: 011
Create Date: 2026-07-07

Bitemporal storage (valid_time × transaction_time) for the live digital twin.
Times are epoch doubles to round-trip exactly with the in-memory domain model.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '012'
down_revision = '011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'twin_events',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('farm_id', sa.String(64), nullable=False),
        sa.Column('kind', sa.String(20), nullable=False),
        sa.Column('payload', sa.JSON, server_default='{}'),
        sa.Column('valid_time', sa.Float, nullable=False),
        sa.Column('ingest_time', sa.Float, nullable=False),
        sa.Column('source_id', sa.String(64), server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_twin_events_farm_id', 'twin_events', ['farm_id'])
    op.create_index('ix_twin_events_kind', 'twin_events', ['kind'])
    op.create_index('ix_twin_events_farm_valid', 'twin_events', ['farm_id', 'valid_time'])
    op.create_index('ix_twin_events_farm_ingest', 'twin_events', ['farm_id', 'ingest_time'])

    op.create_table(
        'twin_state_snapshots',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('farm_id', sa.String(64), nullable=False),
        sa.Column('as_of', sa.Float, nullable=False),
        sa.Column('recorded_at', sa.Float, nullable=False),
        sa.Column('version', sa.Integer, server_default='0'),
        sa.Column('data', sa.JSON, server_default='{}'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_twin_snapshots_farm_id', 'twin_state_snapshots', ['farm_id'])
    op.create_index('ix_twin_snapshots_farm_asof', 'twin_state_snapshots', ['farm_id', 'as_of'])


def downgrade() -> None:
    op.drop_table('twin_state_snapshots')
    op.drop_table('twin_events')
