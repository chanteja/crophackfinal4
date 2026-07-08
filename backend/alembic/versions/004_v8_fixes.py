"""004_v8_fixes

Revision ID: 004
Revises: 003
Create Date: 2026-04-12

Changes:
  - weather_cache: add proper functional unique index on ROUND(lat,2), ROUND(lng,2)
    to replace the broken UniqueConstraint(text(...)) that was in models.py.
    This is the DB-level enforcement that the ORM model alone cannot express.
"""

from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop the malformed constraint if it somehow exists (from a broken schema sync)
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'uq_weather_cache_location'
            ) THEN
                ALTER TABLE weather_cache DROP CONSTRAINT uq_weather_cache_location;
            END IF;
        END
        $$;
    """)

    # Create the correct functional unique index
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_weather_cache_lat_lng_rounded
        ON weather_cache (ROUND(lat::numeric, 2), ROUND(lng::numeric, 2));
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_weather_cache_lat_lng_rounded;")
