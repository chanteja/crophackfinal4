"""Initial schema — farmers, farms, detections, advisories, market_prices, weather_cache

Revision ID: 001_initial
Revises: 
Create Date: 2026-04-06

Changes in v5:
  - Added lat/lng columns to water_advisories
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── farmers ───────────────────────────────────────────────
    op.create_table(
        'farmers',
        sa.Column('id',          postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('phone',       sa.String(15),   nullable=False, unique=True),
        sa.Column('name',        sa.String(100)),
        sa.Column('state',       sa.String(50)),
        sa.Column('district',    sa.String(100)),
        sa.Column('village',     sa.String(100)),
        sa.Column('language',    sa.String(10),   server_default='en'),
        sa.Column('telegram_id', sa.String(50),   unique=True),
        sa.Column('alerts_on',   sa.Boolean(),    server_default='true'),
        sa.Column('is_active',   sa.Boolean(),    server_default='true'),
        sa.Column('created_at',  sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
        sa.Column('updated_at',  sa.DateTime(timezone=True), onupdate=sa.text('NOW()')),
    )
    op.create_index('ix_farmers_phone', 'farmers', ['phone'])

    # ── farms ─────────────────────────────────────────────────
    op.create_table(
        'farms',
        sa.Column('id',           postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('farmer_id',    postgresql.UUID(as_uuid=True), sa.ForeignKey('farmers.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name',         sa.String(100), server_default='My Farm'),
        sa.Column('area_acres',   sa.Numeric(8, 2)),
        sa.Column('soil_type',    sa.String(50)),
        sa.Column('current_crop', sa.String(50)),
        sa.Column('plant_date',   sa.DateTime(timezone=True)),
        sa.Column('lat',          sa.Float()),
        sa.Column('lng',          sa.Float()),
        sa.Column('created_at',   sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )
    op.create_index('ix_farms_farmer_id', 'farms', ['farmer_id'])

    # ── disease_detections ────────────────────────────────────
    op.create_table(
        'disease_detections',
        sa.Column('id',            postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('farmer_id',     postgresql.UUID(as_uuid=True), sa.ForeignKey('farmers.id', ondelete='SET NULL'), nullable=True),
        sa.Column('farm_id',       postgresql.UUID(as_uuid=True), sa.ForeignKey('farms.id',   ondelete='SET NULL'), nullable=True),
        sa.Column('image_s3_key',  sa.Text(), nullable=False),
        sa.Column('image_url',     sa.Text()),
        sa.Column('disease',       sa.String(100)),
        sa.Column('confidence',    sa.Numeric(5, 4)),
        sa.Column('top_3',         postgresql.JSON(), server_default='[]'),
        sa.Column('model_version', sa.String(20)),
        sa.Column('expert_label',  sa.String(100)),
        sa.Column('channel',       sa.String(20),  server_default='web'),
        sa.Column('detected_at',   sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )
    op.create_index('ix_detections_farmer_id', 'disease_detections', ['farmer_id'])
    op.create_index('ix_detections_disease',   'disease_detections', ['disease'])

    # ── water_advisories ──────────────────────────────────────
    op.create_table(
        'water_advisories',
        sa.Column('id',           postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('farm_id',      postgresql.UUID(as_uuid=True), sa.ForeignKey('farms.id', ondelete='SET NULL'), nullable=True),
        sa.Column('crop',         sa.String(50)),
        sa.Column('land_acres',   sa.Numeric(8, 2)),
        sa.Column('soil_type',    sa.String(50)),
        sa.Column('irrigation',   sa.String(50)),
        sa.Column('plant_date',   sa.String(20)),
        sa.Column('temp_c',       sa.Float()),
        sa.Column('rain_pct',     sa.Float()),
        sa.Column('water_litres', sa.Integer()),
        sa.Column('growth_stage', sa.String(20)),
        sa.Column('steps',        postgresql.JSON()),
        sa.Column('lat',          sa.Float()),
        sa.Column('lng',          sa.Float()),
        sa.Column('created_at',   sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )

    # ── market_prices ─────────────────────────────────────────
    op.create_table(
        'market_prices',
        sa.Column('id',          postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('commodity',   sa.String(100), nullable=False),
        sa.Column('mandi',       sa.String(100)),
        sa.Column('district',    sa.String(100)),
        sa.Column('state',       sa.String(50)),
        sa.Column('min_price',   sa.Numeric(10, 2)),
        sa.Column('max_price',   sa.Numeric(10, 2)),
        sa.Column('modal_price', sa.Numeric(10, 2)),
        sa.Column('msp',         sa.Numeric(10, 2)),
        sa.Column('price_date',  sa.DateTime(timezone=True)),
        sa.Column('fetched_at',  sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )
    op.create_index('ix_market_commodity',              'market_prices', ['commodity'])
    op.create_index('ix_market_price_date',             'market_prices', ['price_date'])
    op.create_index('ix_market_state_commodity_date',   'market_prices', ['state', 'commodity', 'price_date'])

    # ── weather_cache ─────────────────────────────────────────
    op.create_table(
        'weather_cache',
        sa.Column('id',         postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('lat',        sa.Float(), nullable=False),
        sa.Column('lng',        sa.Float(), nullable=False),
        sa.Column('data',       postgresql.JSON()),
        sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.text('NOW()')),
    )


def downgrade() -> None:
    op.drop_table('weather_cache')
    op.drop_table('market_prices')
    op.drop_table('water_advisories')
    op.drop_table('disease_detections')
    op.drop_table('farms')
    op.drop_table('farmers')
