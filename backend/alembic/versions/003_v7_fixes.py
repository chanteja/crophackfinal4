"""003_v7_fixes

Revision ID: 003
Revises: 002
Create Date: 2025-04-12

Changes:
  - farmers.updated_at: set server_default=now() so new rows are never NULL
  - market_prices: add unique index on (commodity, mandi, state) to support
    ON CONFLICT DO UPDATE upserts (prevents duplicate row accumulation)
"""

from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002_remove_whatsapp_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Fix 1: farmers.updated_at — backfill NULL values and add server default
    op.execute(
        "UPDATE farmers SET updated_at = created_at WHERE updated_at IS NULL"
    )
    op.alter_column(
        "farmers", "updated_at",
        server_default=sa.text("now()"),
        existing_nullable=True,
    )

    # Fix 2: market_prices — unique index to enable upsert without duplicates
    # Check if index already exists before creating (idempotent)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_indexes
                WHERE tablename = 'market_prices'
                AND indexname = 'uq_market_commodity_mandi_state'
            ) THEN
                CREATE UNIQUE INDEX uq_market_commodity_mandi_state
                ON market_prices (commodity, mandi, state);
            END IF;
        END
        $$;
    """)


def downgrade() -> None:
    op.execute(
        "DROP INDEX IF EXISTS uq_market_commodity_mandi_state"
    )
    op.alter_column(
        "farmers", "updated_at",
        server_default=None,
        existing_nullable=True,
    )
