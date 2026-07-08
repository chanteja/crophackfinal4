"""
backend/alembic/versions/006_v17_streaming.py
─────────────────────────────────────────────
V17 migration: adds tables for streaming callbot, B2B API, disease events,
and active learning queue.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision  = "006_v17_streaming"
down_revision = "005"
branch_labels = None
depends_on    = None


def upgrade():
    # ── disease_events: core telemetry table ─────────────────────────────────
    op.create_table(
        "disease_events",
        sa.Column("id",          sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("phone",       sa.String(20),  nullable=True),
        sa.Column("district",    sa.String(100), nullable=True),
        sa.Column("state",       sa.String(100), nullable=True),
        sa.Column("lat",         sa.Float,       nullable=True),
        sa.Column("lng",         sa.Float,       nullable=True),
        sa.Column("crop",        sa.String(80),  nullable=False, server_default="Unknown"),
        sa.Column("disease_key", sa.String(150), nullable=False),
        sa.Column("confidence",  sa.Float,       nullable=False, server_default="0"),
        sa.Column("risk",        sa.String(20),  nullable=True),
        sa.Column("model_used",  sa.String(30),  nullable=True),
        sa.Column("call_sid",    sa.String(64),  nullable=True),
        sa.Column("created_at",  sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_disease_events_district",    "disease_events", ["district"])
    op.create_index("ix_disease_events_state",       "disease_events", ["state"])
    op.create_index("ix_disease_events_disease_key", "disease_events", ["disease_key"])
    op.create_index("ix_disease_events_created_at",  "disease_events", ["created_at"])
    op.create_index("ix_disease_events_phone",       "disease_events", ["phone"])

    # ── conversation_turns: streaming callbot memory ──────────────────────────
    op.create_table(
        "conversation_turns",
        sa.Column("id",        sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("call_sid",  sa.String(64),  nullable=False, index=True),
        sa.Column("phone",     sa.String(20),  nullable=True),
        sa.Column("role",      sa.String(20),  nullable=False),   # user | assistant
        sa.Column("text",      sa.Text,        nullable=False),
        sa.Column("lang",      sa.String(10),  nullable=True),
        sa.Column("ts",        sa.Float,       nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # ── b2b_api_keys: B2B customer authentication ─────────────────────────────
    op.create_table(
        "b2b_api_keys",
        sa.Column("id",              sa.Integer,     primary_key=True, autoincrement=True),
        sa.Column("customer_name",   sa.String(200), nullable=False),
        sa.Column("tier",            sa.String(20),  nullable=False, server_default="STARTER"),
        sa.Column("key_hash",        sa.String(64),  nullable=False, unique=True, index=True),
        sa.Column("active",          sa.Boolean,     nullable=False, server_default="true"),
        sa.Column("monthly_calls",   sa.Integer,     nullable=False, server_default="0"),
        sa.Column("last_used_at",    sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at",      sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("notes",           sa.Text,        nullable=True),
    )

    # ── labeling_queue: active learning ──────────────────────────────────────
    op.create_table(
        "labeling_queue",
        sa.Column("id",           sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("uid",          sa.String(64),  nullable=False, unique=True, index=True),
        sa.Column("prediction",   sa.String(150), nullable=False),
        sa.Column("confidence",   sa.Float,       nullable=False),
        sa.Column("label",        sa.String(150), nullable=True),   # confirmed by operator
        sa.Column("labeled_by",   sa.String(100), nullable=True),
        sa.Column("status",       sa.String(20),  nullable=False, server_default="pending"),
        sa.Column("call_sid",     sa.String(64),  nullable=True),
        sa.Column("created_at",   sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("labeled_at",   sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_labeling_queue_status",     "labeling_queue", ["status"])
    op.create_index("ix_labeling_queue_created_at", "labeling_queue", ["created_at"])

    # ── outbreak_alerts: computed alerts for push notifications ──────────────
    op.create_table(
        "outbreak_alerts",
        sa.Column("id",            sa.Integer,     primary_key=True, autoincrement=True),
        sa.Column("district",      sa.String(100), nullable=False),
        sa.Column("state",         sa.String(100), nullable=False),
        sa.Column("disease_key",   sa.String(150), nullable=False),
        sa.Column("crop",          sa.String(80),  nullable=True),
        sa.Column("cases_week",    sa.Integer,     nullable=False, server_default="0"),
        sa.Column("surge_factor",  sa.Float,       nullable=True),
        sa.Column("alert_type",    sa.String(30),  nullable=True),   # NEW_OUTBREAK | SURGE
        sa.Column("notified",      sa.Boolean,     nullable=False, server_default="false"),
        sa.Column("created_at",    sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # ── Add language and stream_enabled columns to farmers if not exists ─────
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = [c['name'] for c in inspector.get_columns('farmers')]
    if 'language' not in columns:
        op.add_column(
            "farmers",
            sa.Column("language", sa.String(10), nullable=True, server_default="te"),
        )
    if 'stream_enabled' not in columns:
        op.add_column(
            "farmers",
            sa.Column("stream_enabled", sa.Boolean, nullable=False, server_default="true"),
        )


def downgrade():
    op.drop_table("outbreak_alerts")
    op.drop_table("labeling_queue")
    op.drop_table("b2b_api_keys")
    op.drop_table("conversation_turns")
    op.drop_table("disease_events")
    op.drop_column("farmers", "language")
    op.drop_column("farmers", "stream_enabled")
