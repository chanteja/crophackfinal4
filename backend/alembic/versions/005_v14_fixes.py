"""005_v14_fixes

Revision ID: 005
Revises: 004
Create Date: 2026-04-30

Changes (V14):
  - No schema changes required for V14 bug fixes.
  - All V14 fixes are code-only (callbot_engine, tasks, advisory_service).
  - This migration is a version marker to keep the chain consistent.
  - Adds index on weather_cache (lat, lng) if not already present for
    query planner benefit (the functional unique index from 004 is sufficient
    for uniqueness; this plain index aids lookup scans).
"""

from alembic import op

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add a plain btree index on weather_cache (lat, lng) for scan performance.
    # The functional unique index from migration 004 handles uniqueness.
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_weather_cache_lat_lng
        ON weather_cache (lat, lng);
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_weather_cache_lat_lng;")
