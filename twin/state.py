"""
twin/state.py — the live, continuously-synchronised farm state.

A ``TwinState`` is a set of typed *channels* — each a value with uncertainty,
provenance and a freshness timestamp — plus static farm attributes. Sensed
channels (weather, soil moisture, NDVI, disease, market) are written by the
synchroniser; derived channels (crop stress, expected yield) are recomputed
from physics whenever an input changes. Every mutation bumps ``version`` and
stamps ``as_of``, so a snapshot is an immutable, comparable point in twin-time.

``to_farm_state`` bridges to the V20 ``FarmState`` so the existing estimation,
decision, governance, and simulation engines operate on the live twin unchanged.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from typing import Any, Optional


@dataclass
class Channel:
    value: float
    sigma: float = 0.0
    updated_at: float = field(default_factory=time.time)
    source: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def age_h(self, now: Optional[float] = None) -> float:
        return max(0.0, ((now or time.time()) - self.updated_at) / 3600.0)


# Physically-meaningful channel names (stable contract)
SENSED = ["temp_c", "tmax_c", "tmin_c", "rain_prob_pct", "forecast_rain_mm",
          "humidity_pct", "soil_moisture_pct", "ndvi", "disease_severity",
          "market_price", "soil_temp_c"]
DERIVED = ["crop_stress", "expected_yield_frac", "water_deficit_mm"]


@dataclass
class TwinState:
    farm_id: str
    crop: str = "Rice"
    soil_type: str = "Loamy"
    irrigation_method: str = "Flood"
    land_acres: float = 1.0
    lat: float = 20.59
    lng: float = 78.96
    district: str = "Other"
    planting_time: float = field(default_factory=lambda: time.time() - 30 * 86400)

    channels: dict[str, Channel] = field(default_factory=dict)
    disease_probs: dict[str, float] = field(default_factory=dict)

    # irrigation history rollup
    cumulative_irrigation_l: float = 0.0
    last_irrigation_time: Optional[float] = None
    actions: list = field(default_factory=list)   # farmer action log

    version: int = 0
    as_of: float = 0.0            # twin-time = latest event valid_time folded in

    # ── channel access ────────────────────────────────────────────────────
    def get(self, name: str, default: float | None = None) -> Optional[float]:
        ch = self.channels.get(name)
        return ch.value if ch else default

    def channel(self, name: str) -> Optional[Channel]:
        return self.channels.get(name)

    def set(self, name: str, value: float, *, sigma: float = 0.0, source: str = "",
            t: Optional[float] = None, meta: Optional[dict] = None) -> None:
        self.channels[name] = Channel(value=value, sigma=sigma,
                                      updated_at=t or time.time(),
                                      source=source, meta=meta or {})
        self.version += 1
        self.as_of = max(self.as_of, t or time.time())

    def days_since_planting(self, now: Optional[float] = None) -> int:
        return max(0, int(((now or self.as_of) - self.planting_time) // 86400))

    @property
    def growth_stage(self) -> str:
        d = self.days_since_planting()
        return "early" if d <= 25 else ("mid" if d <= 75 else "late")

    # ── bridge to the V20 decision/simulation engines ─────────────────────
    def to_farm_state(self):
        from intelligence.state import DiseaseBelief, Estimate, FarmState
        fs = FarmState(farm_id=self.farm_id, crop=self.crop, soil_type=self.soil_type,
                       irrigation_method=self.irrigation_method,
                       land_acres=self.land_acres,
                       days_since_planting=self.days_since_planting(),
                       lat=self.lat, lng=self.lng, district=self.district)

        def est(name, conf=0.8):
            ch = self.channels.get(name)
            return Estimate(value=ch.value, sigma=ch.sigma or 1.0, confidence=conf,
                            evidence=[f"twin:{name}<-{ch.source}"]) if ch else None

        fs.soil_moisture = est("soil_moisture_pct", 0.85)
        fs.crop_stress = est("crop_stress", 0.8)
        fs.expected_yield_frac = est("expected_yield_frac", 0.8)
        fs.temp_c = est("temp_c", 0.9)
        fs.rain_prob_pct = est("rain_prob_pct", 0.8)
        fs.forecast_rain_mm = est("forecast_rain_mm", 0.7)
        wd = self.channels.get("water_deficit_mm")
        if wd:
            fs.water_deficit = Estimate(wd.value, wd.sigma or 1.0, 0.8, ["twin"])
        if self.disease_probs:
            fs.disease = DiseaseBelief(probs=dict(self.disease_probs),
                                       evidence=["twin:disease"])
        return fs

    # ── serialisation ─────────────────────────────────────────────────────
    def snapshot_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d

    @classmethod
    def from_snapshot(cls, d: dict[str, Any]) -> "TwinState":
        d = dict(d)
        chans = {k: Channel(**v) for k, v in (d.pop("channels", {}) or {}).items()}
        state = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        state.channels = chans
        return state

    def freshness(self, now: Optional[float] = None) -> dict[str, float]:
        now = now or time.time()
        return {k: round(ch.age_h(now), 3) for k, ch in self.channels.items()}
