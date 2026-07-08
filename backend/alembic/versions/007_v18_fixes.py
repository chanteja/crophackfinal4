"""
007_v18_fixes.py — V18 audit fix migrations

Creates tables that were queried in tasks.py but never migrated:
  - disease_events       (B2B heatmap source data)
  - outbreak_alerts      (nightly_outbreak_detection target)

Also adds missing indexes for performance.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "007_v18_fixes"
down_revision = "006_v17_streaming"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    # ── disease_events ────────────────────────────────────────────────────────
    # Source data for B2B heatmap API (record_disease_event now implemented)
    if "disease_events" not in tables:
        op.create_table(
            "disease_events",
            sa.Column("id",          sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("phone",       sa.String(20),  nullable=False, default=""),
            sa.Column("district",    sa.String(100), nullable=False, default=""),
            sa.Column("state",       sa.String(100), nullable=False, default=""),
            sa.Column("lat",         sa.Float(),     nullable=True),
            sa.Column("lng",         sa.Float(),     nullable=True),
            sa.Column("crop",        sa.String(100), nullable=False, default="Unknown"),
            sa.Column("disease_key", sa.String(200), nullable=False),
            sa.Column("confidence",  sa.Float(),     nullable=False, default=0.0),
            sa.Column("risk",        sa.String(20),  nullable=False, default="MEDIUM"),
            sa.Column("model_used",  sa.String(50),  nullable=False, default="unknown"),
            sa.Column("call_sid",    sa.String(100), nullable=False, default=""),
            sa.Column("created_at",  sa.DateTime(timezone=True),
                      server_default=sa.text("NOW()"), nullable=False),
        )
        op.create_index("ix_disease_events_district",    "disease_events", ["district"])
        op.create_index("ix_disease_events_state",       "disease_events", ["state"])
        op.create_index("ix_disease_events_disease_key", "disease_events", ["disease_key"])
        op.create_index("ix_disease_events_created_at",  "disease_events", ["created_at"])
        op.create_index(
            "ix_disease_events_geo",
            "disease_events",
            ["lat", "lng"],
            postgresql_where=sa.text("lat IS NOT NULL AND lng IS NOT NULL"),
        )

    # ── outbreak_alerts ───────────────────────────────────────────────────────
    # Written by nightly_outbreak_detection Celery task (was queried but never created)
    if "outbreak_alerts" not in tables:
        op.create_table(
            "outbreak_alerts",
            sa.Column("id",          sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("district",    sa.String(100), nullable=False),
            sa.Column("state",       sa.String(100), nullable=False),
            sa.Column("disease_key", sa.String(200), nullable=False),
            sa.Column("severity",    sa.String(20),  nullable=False, default="MEDIUM"),
            sa.Column("case_count",  sa.Integer(),   nullable=False, default=0),
            sa.Column("crops",       postgresql.ARRAY(sa.String()), nullable=True),
            sa.Column("active",      sa.Boolean(),   nullable=False, default=True),
            sa.Column("detected_at", sa.DateTime(timezone=True),
                      server_default=sa.text("NOW()"), nullable=False),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("sms_sent_count", sa.Integer(), nullable=False, default=0),
        )
        op.create_index("ix_outbreak_alerts_district",   "outbreak_alerts", ["district"])
        op.create_index("ix_outbreak_alerts_active",     "outbreak_alerts", ["active"])
        op.create_index("ix_outbreak_alerts_detected_at","outbreak_alerts", ["detected_at"])


def downgrade() -> None:
    op.drop_table("outbreak_alerts")
    op.drop_table("disease_events")
