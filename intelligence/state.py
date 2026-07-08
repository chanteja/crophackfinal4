"""
intelligence/state.py — V20 Decision Intelligence state-space contracts.

Every engine in the platform reads and writes ONLY these typed objects.
No engine passes raw JSON to another engine (Phase 0 of the architecture spec).

Design notes:
  - stdlib-only (dataclasses). Zero new dependencies.
  - All numeric estimates carry (value, sigma, confidence) — no bare scalars
    cross an engine boundary (Phase 3: uncertainty everywhere).
  - EngineOutput is the universal reliability envelope (Phase 8): the
    orchestrator never assumes an engine succeeded.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


# ── Observation layer (Phase 1) ──────────────────────────────────────────────

class Source(str, Enum):
    WEATHER_API = "weather_api"
    WEATHER_CACHE = "weather_cache"
    CLIMATOLOGY = "climatology"
    VISION_ONNX = "vision_onnx"
    VISION_LLM = "vision_llm"
    FARMER_REPORT = "farmer_report"
    HEATMAP = "regional_heatmap"
    DISTRICT_DATA = "district_dataset"
    SENSOR = "sensor"
    DEFAULT_PRIOR = "default_prior"


@dataclass(frozen=True)
class Observation:
    """A single validated measurement. quality ∈ [0,1], uncertainty = 1σ."""
    source: Source
    feature: str
    value: float
    timestamp: float = field(default_factory=time.time)
    quality: float = 1.0
    uncertainty: float = 0.0
    meta: dict = field(default_factory=dict)

    @property
    def age_hours(self) -> float:
        return max(0.0, (time.time() - self.timestamp) / 3600.0)


# ── Estimated hidden state (Phase 2/3) ───────────────────────────────────────

@dataclass
class Estimate:
    """value ± sigma with confidence ∈ [0,1] and evidence provenance."""
    value: float
    sigma: float
    confidence: float
    evidence: list[str] = field(default_factory=list)

    def interval(self, k: float = 1.96) -> tuple[float, float]:
        return (self.value - k * self.sigma, self.value + k * self.sigma)


@dataclass
class DiseaseBelief:
    """Categorical posterior over diseases. probs sums to ≤ 1; remainder = unknown."""
    probs: dict[str, float] = field(default_factory=dict)
    evidence: list[str] = field(default_factory=list)

    @property
    def top(self) -> tuple[str, float]:
        if not self.probs:
            return ("Unknown", 0.0)
        return max(self.probs.items(), key=lambda kv: kv[1])

    @property
    def unknown_mass(self) -> float:
        return max(0.0, 1.0 - sum(self.probs.values()))


@dataclass
class FarmState:
    """The single shared representation every engine operates on."""
    farm_id: str = ""
    crop: str = "Rice"
    soil_type: str = "Loamy"
    irrigation_method: str = "Flood"
    land_acres: float = 1.0
    days_since_planting: int = 30
    lat: float = 20.59
    lng: float = 78.96
    district: str = "Other"

    # Hidden state estimates (populated by estimation engine)
    soil_moisture: Optional[Estimate] = None       # % of field capacity
    water_deficit: Optional[Estimate] = None       # mm
    crop_stress: Optional[Estimate] = None         # 0..1
    expected_yield_frac: Optional[Estimate] = None # fraction of potential yield
    disease: DiseaseBelief = field(default_factory=DiseaseBelief)

    # Exogenous (weather) state
    temp_c: Optional[Estimate] = None
    rain_prob_pct: Optional[Estimate] = None
    forecast_rain_mm: Optional[Estimate] = None

    observations: list[Observation] = field(default_factory=list)

    @property
    def growth_stage(self) -> str:
        d = self.days_since_planting
        if d <= 25:
            return "early"
        if d <= 75:
            return "mid"
        return "late"


# ── Reliability envelope (Phase 8) ───────────────────────────────────────────

class EngineStatus(str, Enum):
    OK = "ok"
    DEGRADED = "degraded"        # succeeded via fallback
    FAILED = "failed"


@dataclass
class EngineOutput:
    """Universal output envelope — orchestrator never assumes success."""
    engine: str
    status: EngineStatus
    result: Any = None
    confidence: float = 0.0
    latency_ms: float = 0.0
    fallback_used: Optional[str] = None
    retry_count: int = 0
    error: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

    @property
    def ok(self) -> bool:
        return self.status in (EngineStatus.OK, EngineStatus.DEGRADED)


# ── Decision objects (Phases 4–7) ────────────────────────────────────────────

@dataclass
class Action:
    key: str                    # e.g. "irrigate_today"
    label: str
    water_litres: int = 0
    cost_inr: float = 0.0
    params: dict = field(default_factory=dict)


@dataclass
class SimulatedFuture:
    action: Action
    yield_frac_mean: float
    yield_frac_p10: float
    yield_frac_p90: float
    disease_risk: float
    water_used_l: float
    profit_index_mean: float
    profit_index_sigma: float
    n_samples: int


@dataclass
class Decision:
    decision_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    action: Optional[Action] = None
    utility: float = 0.0
    confidence: float = 0.0
    tier: str = "abstain"                 # auto | review | abstain
    ranking: list[dict] = field(default_factory=list)
    explanation: dict = field(default_factory=dict)
    engine_health: list[EngineOutput] = field(default_factory=list)
    governance: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
