"""v19 call summaries table

Revision ID: 008
Revises: 007
Create Date: 2026-05-04
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '008'
down_revision = '007_v18_fixes'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'call_summaries',
        sa.Column('call_sid',    sa.String(64),  primary_key=True),
        sa.Column('caller_hash', sa.String(16),  nullable=True),
        sa.Column('duration_s',  sa.Integer(),   nullable=True),
        sa.Column('lang',        sa.String(8),   nullable=True),
        sa.Column('intent',      sa.String(64),  nullable=True),
        sa.Column('slots',       JSONB(),         nullable=True),
        sa.Column('state_final', sa.String(64),  nullable=True),
        sa.Column('call_status', sa.String(32),  nullable=True),
        sa.Column('ended_at',    sa.String(32),  nullable=True),
        sa.Column('version',     sa.String(8),   nullable=True),
    )


def downgrade() -> None:
    op.drop_table('call_summaries')
