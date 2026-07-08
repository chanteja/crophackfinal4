"""
intelligence/observation.py — Phase 1: Observation Layer.

Converts heterogeneous raw inputs into validated Observation objects.
No recommendation logic lives here.

Responsibilities:
  - physical-range validation (reject impossible values)
  - rate-of-change anomaly detection (moisture 48% → 5% overnight = sensor fault)
  - staleness decay of quality
  - per-source base trust weights
"""

from __future__ import annotations

import logging
import math
import time
from typing import Optional

from intelligence.state import Observation, Source

logger = logging.getLogger("cropdoctor.intelligence.observation")

# Physically plausible ranges per feature (India agro context)
FEATURE_RANGES: dict[str, tuple[float, float]] = {
    "temp_c": (-10.0, 55.0),
    "humidity_pct": (0.0, 100.0),
    "rain_prob_pct": (0.0, 100.0),
    "rain_mm": (0.0, 500.0),
    "soil_moisture_pct": (0.0, 100.0),
    "wind_ms": (0.0, 60.0),
    "disease_confidence": (0.0, 1.0),
}

# Base trust per source (calibratable via learning engine)
SOURCE_TRUST: dict[Source, float] = {
    Source.WEATHER_API: 0.95,
    Source.WEATHER_CACHE: 0.80,
    Source.CLIMATOLOGY: 0.55,
    Source.VISION_ONNX: 0.85,
    Source.VISION_LLM: 0.70,
    Source.FARMER_REPORT: 0.60,
    Source.HEATMAP: 0.75,
    Source.DISTRICT_DATA: 0.70,
    Source.SENSOR: 0.90,
    Source.DEFAULT_PRIOR: 0.30,
}

# Half-life (hours) for quality decay per feature
STALENESS_HALFLIFE_H: dict[str, float] = {
    "temp_c": 6.0,
    "rain_prob_pct": 12.0,
    "rain_mm": 12.0,
    "soil_moisture_pct": 24.0,
    "humidity_pct": 6.0,
    "disease_confidence": 72.0,
}

MAX_HOURLY_DELTA: dict[str, float] = {
    "soil_moisture_pct": 15.0,   # >15%/h change without rain event is anomalous
    "temp_c": 8.0,
}


def validate(source: Source, feature: str, value: float,
             timestamp: Optional[float] = None,
             previous: Optional[Observation] = None,
             meta: Optional[dict] = None) -> Optional[Observation]:
    """Return a validated Observation or None if the reading is rejected."""
    ts = timestamp or time.time()
    lo, hi = FEATURE_RANGES.get(feature, (-math.inf, math.inf))
    if not (lo <= value <= hi) or not math.isfinite(value):
        logger.warning("Rejected %s.%s=%s (outside [%s,%s])", source, feature, value, lo, hi)
        return None

    quality = SOURCE_TRUST.get(source, 0.5)

    # Staleness decay: quality *= 2^(-age/halflife)
    halflife = STALENESS_HALFLIFE_H.get(feature)
    if halflife:
        age_h = max(0.0, (time.time() - ts) / 3600.0)
        quality *= 2.0 ** (-age_h / halflife)

    # Rate-of-change anomaly check against previous observation of same feature
    if previous is not None and previous.feature == feature:
        dt_h = max(1e-6, (ts - previous.timestamp) / 3600.0)
        max_delta = MAX_HOURLY_DELTA.get(feature)
        if max_delta is not None and abs(value - previous.value) / dt_h > max_delta:
            # Don't discard — flag and heavily downweight (governance may exclude it)
            quality *= 0.25
            meta = dict(meta or {}, anomaly="rate_of_change",
                        prev=previous.value, delta_per_h=(value - previous.value) / dt_h)
            logger.warning("Anomalous %s: %.2f→%.2f in %.2fh", feature, previous.value, value, dt_h)

    # Uncertainty heuristic: lower quality → wider sigma relative to range span
    span = (hi - lo) if math.isfinite(hi - lo) else abs(value) or 1.0
    uncertainty = span * 0.02 * (1.0 / max(quality, 0.05))

    return Observation(source=source, feature=feature, value=float(value),
                       timestamp=ts, quality=round(quality, 4),
                       uncertainty=round(uncertainty, 4), meta=meta or {})


def fuse(observations: list[Observation]) -> Optional[tuple[float, float, float]]:
    """
    Inverse-variance weighted fusion of same-feature observations.
    Returns (value, sigma, confidence) or None if no usable observations.
    Weights combine 1/σ² with source quality.
    """
    usable = [o for o in observations if o.quality > 0.05]
    if not usable:
        return None
    weights, values = [], []
    for o in usable:
        w = o.quality / max(o.uncertainty, 1e-6) ** 2
        weights.append(w)
        values.append(o.value)
    total_w = sum(weights)
    value = sum(w * v for w, v in zip(weights, values)) / total_w
    sigma = math.sqrt(1.0 / total_w) if total_w > 0 else float("inf")
    # Confidence: best source quality, boosted by agreement of multiple sources
    best_q = max(o.quality for o in usable)
    agreement_boost = min(0.10, 0.03 * (len(usable) - 1))
    confidence = min(0.99, best_q + agreement_boost)
    return (value, sigma, confidence)
