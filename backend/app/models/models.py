"""
app/models/models.py — SQLAlchemy ORM models.

v8 Fixes:
  - CRITICAL: WeatherCache.__table_args__ used UniqueConstraint(text("ROUND(...)"))
    which is not valid SQLAlchemy syntax — UniqueConstraint only accepts column
    names, not text() expressions. This crashed table creation/reflection.
    Fixed: replaced with a proper Index using func.round() for the functional
    unique index. The corresponding DB-level unique constraint is in migration 004.
  - All v7 fixes retained (Farmer.updated_at server_default, etc.).
"""

import uuid
from datetime import datetime
from sqlalchemy import (
    Column, String, Boolean, DateTime, Numeric, Index,
    ForeignKey, Text, Integer, Float, JSON, UniqueConstraint
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from backend.app.core.database import Base


class Farmer(Base):
    __tablename__ = "farmers"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    phone       = Column(String(15), unique=True, nullable=False, index=True)
    name        = Column(String(100))
    state       = Column(String(50))
    district    = Column(String(100))
    village     = Column(String(100))
    language    = Column(String(10), default="en")
    telegram_id = Column(String(50), unique=True, nullable=True)
    alerts_on   = Column(Boolean, default=True)
    is_active   = Column(Boolean, default=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())
    updated_at  = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    farms      = relationship("Farm", back_populates="farmer", cascade="all, delete-orphan")
    detections = relationship("DiseaseDetection", back_populates="farmer")


class Farm(Base):
    __tablename__ = "farms"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    farmer_id    = Column(UUID(as_uuid=True), ForeignKey("farmers.id"), nullable=False, index=True)
    name         = Column(String(100), default="My Farm")
    area_acres   = Column(Numeric(8, 2))
    soil_type    = Column(String(50))
    current_crop = Column(String(50))
    plant_date   = Column(DateTime(timezone=True), nullable=True)
    lat          = Column(Float, nullable=True)
    lng          = Column(Float, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    farmer     = relationship("Farmer", back_populates="farms")
    detections = relationship("DiseaseDetection", back_populates="farm")
    advisories = relationship("WaterAdvisory", back_populates="farm")


class DiseaseDetection(Base):
    __tablename__ = "disease_detections"

    id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    farmer_id     = Column(UUID(as_uuid=True), ForeignKey("farmers.id"), nullable=True, index=True)
    farm_id       = Column(UUID(as_uuid=True), ForeignKey("farms.id"), nullable=True)
    image_s3_key  = Column(Text, nullable=False)
    image_url     = Column(Text, nullable=True)
    disease       = Column(String(100))
    confidence    = Column(Numeric(5, 4))
    top_3         = Column(JSON, default=list)
    model_version = Column(String(20))
    expert_label  = Column(String(100), nullable=True)
    channel       = Column(String(20), default="web")
    detected_at   = Column(DateTime(timezone=True), server_default=func.now())

    farmer = relationship("Farmer", back_populates="detections")
    farm   = relationship("Farm", back_populates="detections")


class WaterAdvisory(Base):
    __tablename__ = "water_advisories"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    farm_id      = Column(UUID(as_uuid=True), ForeignKey("farms.id"), nullable=True)
    crop         = Column(String(50))
    land_acres   = Column(Numeric(8, 2))
    soil_type    = Column(String(50))
    irrigation   = Column(String(50))
    plant_date   = Column(String(20))
    temp_c       = Column(Float)
    rain_pct     = Column(Float)
    water_litres = Column(Integer)
    growth_stage = Column(String(20))
    steps        = Column(JSON)
    lat          = Column(Float, nullable=True)
    lng          = Column(Float, nullable=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    farm = relationship("Farm", back_populates="advisories")


class WeatherCache(Base):
    __tablename__ = "weather_cache"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lat        = Column(Float, nullable=False)
    lng        = Column(Float, nullable=False)
    data       = Column(JSON)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now())

    # FIX V14: Previous functional Index used anonymous Column() objects which
    # don't reference the table's actual columns — causes autogenerate drift.
    # Real uniqueness enforced by migration 004 (CREATE UNIQUE INDEX ... ROUND(lat,2)).
    # ORM-side: simple plain index on lat/lng for query planning.
    __table_args__ = (
        Index("ix_weather_cache_lat_lng", "lat", "lng"),
    )


class MarketPrice(Base):
    __tablename__ = "market_prices"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    commodity   = Column(String(100), nullable=False, index=True)
    mandi       = Column(String(100))
    district    = Column(String(100))
    state       = Column(String(50), index=True)
    min_price   = Column(Numeric(10, 2))
    max_price   = Column(Numeric(10, 2))
    modal_price = Column(Numeric(10, 2))
    msp         = Column(Numeric(10, 2), nullable=True)
    price_date  = Column(DateTime(timezone=True))
    fetched_at  = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_market_state_commodity_date", "state", "commodity", "price_date"),
    )


# ── V20: Decision Intelligence persistence (Phases 9–10) ─────────────────────

class DecisionRecord(Base):
    """Every governed decision is persisted as an experiment (Phase 9)."""
    __tablename__ = "decision_records"

    id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    farmer_id     = Column(UUID(as_uuid=True), ForeignKey("farmers.id"), nullable=True, index=True)
    farm_id       = Column(UUID(as_uuid=True), ForeignKey("farms.id"), nullable=True, index=True)
    decision_type = Column(String(30), default="irrigation")
    action_key    = Column(String(50), nullable=True)   # NULL = abstained
    tier          = Column(String(10), nullable=False)  # auto | review | abstain
    confidence    = Column(Numeric(4, 3))
    utility       = Column(Float, nullable=True)
    ranking       = Column(JSON, default=list)
    explanation   = Column(JSON, default=dict)
    governance    = Column(JSON, default=dict)
    engine_health = Column(JSON, default=list)
    state_snapshot = Column(JSON, default=dict)          # FarmState estimates at decision time
    predicted_yield_frac = Column(Float, nullable=True)
    predicted_disease_prob = Column(Float, nullable=True)
    created_at    = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class OutcomeRecord(Base):
    """Observed reality for a DecisionRecord — closes the learning loop."""
    __tablename__ = "outcome_records"

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    decision_id        = Column(UUID(as_uuid=True), ForeignKey("decision_records.id"),
                                nullable=False, index=True)
    action_followed    = Column(Boolean, nullable=True)
    actual_yield_frac  = Column(Float, nullable=True)
    disease_occurred   = Column(Boolean, nullable=True)
    disease_observed   = Column(String(100), nullable=True)
    actual_rain_mm     = Column(Float, nullable=True)
    disease_brier      = Column(Float, nullable=True)
    yield_abs_error    = Column(Float, nullable=True)
    notes              = Column(Text, nullable=True)
    reported_at        = Column(DateTime(timezone=True), server_default=func.now())


# ── V21: Learning Platform persistence (agrilearn flywheel) ──────────────────
# These tables are the durable backing for the in-memory PlatformRepo. Records
# are stored as JSON so the pure-logic learners in agrilearn/ need no ORM.

class FeatureSnapshot(Base):
    """Point-in-time feature vector captured at decision time (feature store)."""
    __tablename__ = "feature_snapshots"

    id                   = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entity_id            = Column(String(64), index=True)     # farm_id / synthetic key
    decision_id          = Column(UUID(as_uuid=True), index=True)
    features             = Column(JSON, default=dict)
    feature_set_version  = Column(String(10), default="v1")
    ts                   = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class DecisionMemory(Base):
    """Context embedding + outcome for retrieval-augmented recommendations."""
    __tablename__ = "decision_memory"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    decision_id  = Column(UUID(as_uuid=True), unique=True, nullable=False, index=True)
    embedding    = Column(JSON, default=list)     # pgvector in production
    context      = Column(JSON, default=dict)
    action_key   = Column(String(50), nullable=True)
    reward       = Column(Float, nullable=True)
    outcome      = Column(JSON, default=dict)
    ts           = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class LearnedParameter(Base):
    """Versioned, scoped learned parameter (replaces V20 static constants)."""
    __tablename__ = "learned_parameters"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name            = Column(String(80), nullable=False)
    scope           = Column(String(80), nullable=False, default="global")
    value           = Column(JSON)
    n_observations  = Column(Integer, default=0)
    version         = Column(Integer, default=1)
    updated_at      = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("name", "scope", name="uq_learned_param_name_scope"),
        Index("ix_learned_parameters_name_scope", "name", "scope"),
    )


class PolicyStateRow(Base):
    """Serialised contextual-bandit sufficient statistics."""
    __tablename__ = "policy_state"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key         = Column(String(50), unique=True, nullable=False, index=True)
    payload     = Column(JSON, default=dict)
    n_updates   = Column(Integer, default=0)
    updated_at  = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class KGEdgeRow(Base):
    """A weighted, evidence-counted edge in the agricultural knowledge graph."""
    __tablename__ = "kg_edges"

    id              = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source          = Column(String(120), nullable=False, index=True)
    relation        = Column(String(40), nullable=False)
    target          = Column(String(120), nullable=False)
    weight          = Column(Float, default=0.0)
    n_observations  = Column(Integer, default=0)
    context         = Column(JSON, default=dict)
    updated_at      = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("source", "relation", "target", name="uq_kg_edge"),
        Index("ix_kg_edges_source_relation", "source", "relation"),
    )


class LearningEventRow(Base):
    """Append-only training record: every recommendation becomes a row here."""
    __tablename__ = "learning_events"

    id                    = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    decision_id           = Column(UUID(as_uuid=True), unique=True, nullable=False, index=True)
    context               = Column(JSON, default=dict)
    action_key            = Column(String(50), nullable=True)
    predicted             = Column(JSON, default=dict)
    reward                = Column(Float, nullable=True)
    outcome               = Column(JSON, default=dict)
    consumed_by_training  = Column(Boolean, default=False, index=True)
    ts                    = Column(DateTime(timezone=True), server_default=func.now(), index=True)


# ── V22: Continuous self-improvement persistence (agrilearn.continual) ───────

class ModelVersionRow(Base):
    """Immutable checkpoint of the whole learner state (for rollback/audit)."""
    __tablename__ = "model_versions"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    version     = Column(Integer, unique=True, nullable=False, index=True)
    status      = Column(String(16), default="candidate")   # candidate|active|archived|rolled_back
    artifact    = Column(JSON, default=dict)                 # full restorable state
    metrics     = Column(JSON, default=dict)
    parent      = Column(Integer, nullable=True)
    notes       = Column(Text, nullable=True)
    created_at  = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class ContinualState(Base):
    """Generic JSON blobs for online-learning state (calibration, drift, scheduler)."""
    __tablename__ = "continual_state"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key         = Column(String(60), unique=True, nullable=False, index=True)
    payload     = Column(JSON, default=dict)
    updated_at  = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class EvaluationRecordRow(Base):
    """Metrics over a window of resolved decisions (self-improvement audit)."""
    __tablename__ = "evaluation_records"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    metrics        = Column(JSON, default=dict)
    model_version  = Column(Integer, nullable=True, index=True)
    n              = Column(Integer, default=0)
    created_at     = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class DriftReportRow(Base):
    """A single feature/model drift check."""
    __tablename__ = "drift_reports"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind           = Column(String(10), nullable=False, index=True)   # feature|model
    score          = Column(Float, default=0.0)
    threshold      = Column(Float, default=0.0)
    drifted        = Column(Boolean, default=False, index=True)
    detail         = Column(JSON, default=dict)
    model_version  = Column(Integer, nullable=True)
    created_at     = Column(DateTime(timezone=True), server_default=func.now(), index=True)


# ── V23: Real-Time Digital Twin persistence (bitemporal) ─────────────────────

class TwinEventRow(Base):
    """Append-only bitemporal event log driving the digital twin."""
    __tablename__ = "twin_events"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    farm_id     = Column(String(64), nullable=False, index=True)
    kind        = Column(String(20), nullable=False, index=True)
    payload     = Column(JSON, default=dict)
    valid_time  = Column(Float, nullable=False)      # epoch: when true in the world
    ingest_time = Column(Float, nullable=False)      # epoch: when the twin learned it
    source_id   = Column(String(64), default="")
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_twin_events_farm_valid", "farm_id", "valid_time"),
        Index("ix_twin_events_farm_ingest", "farm_id", "ingest_time"),
    )


class TwinStateSnapshotRow(Base):
    """Bitemporal snapshot of the synchronised twin state."""
    __tablename__ = "twin_state_snapshots"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    farm_id     = Column(String(64), nullable=False, index=True)
    as_of       = Column(Float, nullable=False)      # valid_time of the snapshot
    recorded_at = Column(Float, nullable=False)      # transaction_time
    version     = Column(Integer, default=0)
    data        = Column(JSON, default=dict)
    created_at  = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_twin_snapshots_farm_asof", "farm_id", "as_of"),
    )


# ── V24: Multi-Agent decision log ────────────────────────────────────────────

class AgentDecisionRow(Base):
    """Final collaborative recommendation + full agent transcript (audit)."""
    __tablename__ = "agent_decisions"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    farm_id        = Column(String(64), nullable=False, index=True)
    primary_action = Column(String(50), nullable=True)
    confidence     = Column(Float, default=0.0)
    decisions      = Column(JSON, default=dict)
    advisories     = Column(JSON, default=dict)
    dissent        = Column(JSON, default=list)
    contributors   = Column(JSON, default=list)
    explanation    = Column(JSON, default=dict)
    created_at     = Column(DateTime(timezone=True), server_default=func.now(), index=True)


# ── V28: Network Intelligence persistence (ANONYMIZED — no farmer identity) ───

class NetworkContributionRow(Base):
    """An anonymized network contribution. Stores a salted token + coarse cell —
    never a farmer id or precise coordinate (privacy boundary is at ingest)."""
    __tablename__ = "network_contributions"

    id           = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token        = Column(String(32), index=True)         # anonymized pseudonym
    cell         = Column(String(24), index=True)         # coarse grid cell
    crop         = Column(String(40), index=True)
    signal_type  = Column(String(20), index=True)
    value        = Column(Float, nullable=True)
    payload      = Column(JSON, default=dict)
    ts           = Column(Float, index=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_network_contrib_cell_crop", "cell", "crop"),
    )


class OutbreakEventRow(Base):
    """A detected regional outbreak (cell-level; no individual data)."""
    __tablename__ = "outbreak_events"

    id           = Column(String(12), primary_key=True)
    cell         = Column(String(24), index=True)
    crop         = Column(String(40))
    disease      = Column(String(80))
    severity     = Column(Float)
    n_reports    = Column(Integer)
    rate         = Column(Float)
    baseline     = Column(Float)
    confidence   = Column(Float)
    detected_at  = Column(Float, index=True)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())


class KnowledgeItemRow(Base):
    """A diffusible knowledge item (validated practice or outbreak alert)."""
    __tablename__ = "network_knowledge"

    id           = Column(String(12), primary_key=True)
    topic        = Column(String(80), index=True)
    origin_cell  = Column(String(24))
    crop         = Column(String(40))
    content      = Column(JSON, default=dict)
    evidence_n   = Column(Integer, default=0)
    validated    = Column(Boolean, default=False)
    diffused_to  = Column(JSON, default=list)
    created_at   = Column(DateTime(timezone=True), server_default=func.now())


# ── V30: Explanation records (self-contained; outlive the model) ─────────────

class ExplanationRecord(Base):
    """A recommendation's explanation, stored as a self-contained versioned
    document. It remains valid and renderable after its model is replaced."""
    __tablename__ = "explanation_records"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    explanation_id = Column(String(40), unique=True, nullable=False, index=True)
    decision_id    = Column(String(40), nullable=True, index=True)
    schema_version = Column(String(10), nullable=False)
    model_name     = Column(String(60))
    model_version  = Column(String(20))
    recommendation = Column(String(60), nullable=True)
    confidence     = Column(Float, nullable=True)
    payload        = Column(JSON, default=dict)          # full serialised Explanation
    created_at     = Column(DateTime(timezone=True), server_default=func.now(), index=True)


# ── V31: Enterprise control-plane (multi-tenant; additive) ───────────────────

class TenantRow(Base):
    __tablename__ = "tenants"
    id             = Column(String(16), primary_key=True)
    name           = Column(String(120), nullable=False)
    plan           = Column(String(20), default="starter")
    status         = Column(String(16), default="active")
    data_residency = Column(String(8), default="IN")
    settings       = Column(JSON, default=dict)
    created_at     = Column(DateTime(timezone=True), server_default=func.now())


class OrganizationRow(Base):
    __tablename__ = "organizations"
    id         = Column(String(16), primary_key=True)
    tenant_id  = Column(String(16), index=True, nullable=False)
    name       = Column(String(120), nullable=False)
    parent_id  = Column(String(16), nullable=True, index=True)
    kind       = Column(String(16), default="org")
    path       = Column(Text)
    __table_args__ = (Index("ix_org_tenant_path", "tenant_id", "path"),)


class EnterpriseUserRow(Base):
    __tablename__ = "enterprise_users"
    id         = Column(String(16), primary_key=True)
    tenant_id  = Column(String(16), index=True, nullable=False)
    email      = Column(String(160), index=True)
    name       = Column(String(120))


class MembershipRow(Base):
    __tablename__ = "memberships"
    id       = Column(String(16), primary_key=True)
    user_id  = Column(String(16), index=True, nullable=False)
    org_id   = Column(String(16), index=True, nullable=False)
    role     = Column(String(20), nullable=False)


class ApiKeyRow(Base):
    __tablename__ = "api_keys"
    id         = Column(String(16), primary_key=True)
    tenant_id  = Column(String(16), index=True, nullable=False)
    key_hash   = Column(String(64), unique=True, index=True, nullable=False)
    label      = Column(String(80))
    plan       = Column(String(20), default="starter")
    scopes     = Column(JSON, default=list)
    active     = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AuditEntryRow(Base):
    __tablename__ = "audit_entries"
    id         = Column(String(16), primary_key=True)
    tenant_id  = Column(String(16), index=True, nullable=False)
    actor      = Column(String(120))
    action     = Column(String(60), index=True)
    resource   = Column(String(120))
    result     = Column(String(16), default="success")
    detail     = Column(JSON, default=dict)
    ts         = Column(Float, index=True)
    prev_hash  = Column(String(64))
    hash       = Column(String(64))


class UsageRecordRow(Base):
    __tablename__ = "usage_records"
    id         = Column(String(16), primary_key=True)
    tenant_id  = Column(String(16), index=True, nullable=False)
    metric     = Column(String(30), index=True)
    quantity   = Column(Float, default=1.0)
    org_id     = Column(String(16), nullable=True, index=True)
    ts         = Column(Float, index=True)


class InvoiceRow(Base):
    __tablename__ = "invoices"
    id         = Column(String(16), primary_key=True)
    tenant_id  = Column(String(16), index=True, nullable=False)
    period     = Column(String(16), index=True)
    line_items = Column(JSON, default=list)
    total      = Column(Numeric(12, 2))
    currency   = Column(String(8), default="INR")
    status     = Column(String(16), default="draft")
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class FleetNodeRow(Base):
    __tablename__ = "fleet_nodes"
    id             = Column(String(16), primary_key=True)
    tenant_id      = Column(String(16), index=True, nullable=False)
    kind           = Column(String(24), index=True)
    name           = Column(String(120))
    status         = Column(String(16), default="unknown", index=True)
    org_id         = Column(String(16), nullable=True, index=True)
    last_heartbeat = Column(Float, default=0.0)
    meta           = Column(JSON, default=dict)
