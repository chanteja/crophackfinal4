"""
foundation/schema.py — the unified agricultural input + vectoriser.

One representation for every domain: a ``FoundationInput`` gathers the signals
that matter across Disease, Nutrition, Water, Climate, Yield, Market and Soil,
and ``vectorize`` maps it to a fixed-order numeric vector the encoder consumes.
This is the "one shared representation instead of many disconnected models"
contract — every downstream domain reads the SAME input schema and the SAME
embedding.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

DOMAINS = ["disease", "nutrition", "water", "climate", "yield", "market", "soil"]

# multi-task target each domain head predicts (all scaled to sensible ranges)
DOMAIN_RANGE = {  # sensible clamp range per domain output
    "disease": (0.0, 1.0), "nutrition": (0.0, 1.0), "water": (0.0, 1.0),
    "climate": (0.0, 15.0), "yield": (0.1, 1.0), "market": (0.0, 1.0),
    "soil": (0.0, 1.0),
}

DOMAIN_TARGET = {
    "disease": "disease_severity",       # 0..1
    "nutrition": "nutrient_adequacy",    # 0..1
    "water": "water_stress",             # 0..1
    "climate": "et0",                    # mm/day
    "yield": "yield_frac",               # 0..1
    "market": "sell_favorability",       # 0..1
    "soil": "soil_health",               # 0..1
}

CROPS = ["Rice", "Wheat", "Cotton", "Maize", "Sugarcane", "Soybean", "Tomato",
         "Potato", "Onion", "Groundnut"]
SOILS = ["Sandy", "Loamy", "Clayey", "Black", "Red"]
STAGES = ["early", "mid", "late"]


@dataclass
class FoundationInput:
    crop: str = "Rice"
    soil_type: str = "Loamy"
    stage: str = "mid"
    # climate / water
    temp_c: float = 30.0
    rain_mm: float = 5.0
    humidity_pct: float = 60.0
    irrigation_mm: float = 0.0
    soil_moisture_pct: float = 60.0
    # nutrition
    fertilizer_delay_days: float = 0.0
    nitrogen_index: float = 0.6          # 0..1 available N proxy
    # disease
    disease_pressure: float = 0.1        # 0..1 observed/priored
    # market / soil / phenology
    market_price: float = 2000.0
    days_since_planting: int = 45
    ndvi: float = 0.6
    lat: float = 20.59

    extra: dict[str, Any] = field(default_factory=dict)


# fixed numeric feature order (numeric part; categoricals one-hot appended)
_NUMERIC = [
    ("temp_c", 0, 50), ("rain_mm", 0, 60), ("humidity_pct", 0, 100),
    ("irrigation_mm", 0, 80), ("soil_moisture_pct", 0, 100),
    ("fertilizer_delay_days", 0, 40), ("nitrogen_index", 0, 1),
    ("disease_pressure", 0, 1), ("market_price", 500, 8000),
    ("days_since_planting", 0, 200), ("ndvi", 0, 1), ("lat", 6, 37),
]


def _norm(x, lo, hi):
    return 0.0 if hi <= lo else max(0.0, min(1.0, (float(x) - lo) / (hi - lo)))


def _onehot(v, vocab):
    out = [0.0] * (len(vocab) + 1)
    try:
        out[vocab.index(v)] = 1.0
    except (ValueError, TypeError):
        out[-1] = 1.0
    return out


def vector_names() -> list[str]:
    names = [n for n, _, _ in _NUMERIC]
    names += [f"crop={c}" for c in CROPS] + ["crop=other"]
    names += [f"soil={s}" for s in SOILS] + ["soil=other"]
    names += [f"stage={s}" for s in STAGES] + ["stage=other"]
    return names


VECTOR_NAMES = vector_names()
INPUT_DIM = len(VECTOR_NAMES)


def vectorize(inp: FoundationInput) -> list[float]:
    vec = [_norm(getattr(inp, n), lo, hi) for n, lo, hi in _NUMERIC]
    vec += _onehot(inp.crop, CROPS)
    vec += _onehot(inp.soil_type, SOILS)
    vec += _onehot(inp.stage, STAGES)
    return vec
