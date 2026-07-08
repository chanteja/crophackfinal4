"""v21 learning platform: feature store, memory, params, policy, KG, events

Revision ID: 010
Revises: 009
Create Date: 2026-07-06

Backing tables for the agrilearn learning flywheel. All learner state is stored
as JSON so the pure-logic subsystems in agrilearn/ require no ORM coupling.
On Postgres 12+ prefer JSONB + (optionally) pgvector for decision_memory.embedding.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = '010'
down_revision = '009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'feature_snapshots',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('entity_id', sa.String(64)),
        sa.Column('decision_id', UUID(as_uuid=True)),
        sa.Column('features', sa.JSON, server_default='{}'),
        sa.Column('feature_set_version', sa.String(10), server_default='v1'),
        sa.Column('ts', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_feature_snapshots_entity_id', 'feature_snapshots', ['entity_id'])
    op.create_index('ix_feature_snapshots_decision_id', 'feature_snapshots', ['decision_id'])
    op.create_index('ix_feature_snapshots_ts', 'feature_snapshots', ['ts'])

    op.create_table(
        'decision_memory',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('decision_id', UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column('embedding', sa.JSON, server_default='[]'),
        sa.Column('context', sa.JSON, server_default='{}'),
        sa.Column('action_key', sa.String(50), nullable=True),
        sa.Column('reward', sa.Float, nullable=True),
        sa.Column('outcome', sa.JSON, server_default='{}'),
        sa.Column('ts', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_decision_memory_decision_id', 'decision_memory', ['decision_id'])
    op.create_index('ix_decision_memory_ts', 'decision_memory', ['ts'])

    op.create_table(
        'learned_parameters',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(80), nullable=False),
        sa.Column('scope', sa.String(80), nullable=False, server_default='global'),
        sa.Column('value', sa.JSON),
        sa.Column('n_observations', sa.Integer, server_default='0'),
        sa.Column('version', sa.Integer, server_default='1'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.UniqueConstraint('name', 'scope', name='uq_learned_param_name_scope'),
    )
    op.create_index('ix_learned_parameters_name_scope', 'learned_parameters', ['name', 'scope'])

    op.create_table(
        'policy_state',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('key', sa.String(50), nullable=False, unique=True),
        sa.Column('payload', sa.JSON, server_default='{}'),
        sa.Column('n_updates', sa.Integer, server_default='0'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_policy_state_key', 'policy_state', ['key'])

    op.create_table(
        'kg_edges',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('source', sa.String(120), nullable=False),
        sa.Column('relation', sa.String(40), nullable=False),
        sa.Column('target', sa.String(120), nullable=False),
        sa.Column('weight', sa.Float, server_default='0'),
        sa.Column('n_observations', sa.Integer, server_default='0'),
        sa.Column('context', sa.JSON, server_default='{}'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()')),
        sa.UniqueConstraint('source', 'relation', 'target', name='uq_kg_edge'),
    )
    op.create_index('ix_kg_edges_source', 'kg_edges', ['source'])
    op.create_index('ix_kg_edges_source_relation', 'kg_edges', ['source', 'relation'])

    op.create_table(
        'learning_events',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('decision_id', UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column('context', sa.JSON, server_default='{}'),
        sa.Column('action_key', sa.String(50), nullable=True),
        sa.Column('predicted', sa.JSON, server_default='{}'),
        sa.Column('reward', sa.Float, nullable=True),
        sa.Column('outcome', sa.JSON, server_default='{}'),
        sa.Column('consumed_by_training', sa.Boolean, server_default=sa.text('false')),
        sa.Column('ts', sa.DateTime(timezone=True), server_default=sa.text('now()')),
    )
    op.create_index('ix_learning_events_decision_id', 'learning_events', ['decision_id'])
    op.create_index('ix_learning_events_consumed', 'learning_events', ['consumed_by_training'])
    op.create_index('ix_learning_events_ts', 'learning_events', ['ts'])


def downgrade() -> None:
    op.drop_table('learning_events')
    op.drop_table('kg_edges')
    op.drop_table('policy_state')
    op.drop_table('learned_parameters')
    op.drop_table('decision_memory')
    op.drop_table('feature_snapshots')
