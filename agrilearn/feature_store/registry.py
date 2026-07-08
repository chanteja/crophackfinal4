"""
agrilearn/feature_store/registry.py — feature definitions + deterministic encoding.

A feature store's job is (1) a single, versioned definition of every signal a
model may use, and (2) a *point-in-time-correct* assembly so training never
sees information that wasn't available at decision time. We get the second
property for free because every snapshot is assembled from the FarmState *as it
was scored* and stamped with the decision id/timestamp.

`assemble()` produces a human-readable raw feature dict; `vectorize()` maps it
to a fixed-order normalised float vector shared by the embedder, the bandit,
and the calibration models — so all learners see identical inputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

# Low-cardinality vocabularies (mirror advisory_service constants). Unknown
# values fall through to an "other" bucket so the vector length is stable.
CROPS = ["Rice", "Wheat", "Cotton", "Maize", "Sugarcane", "Soybean", "Tomato",
         "Potato", "Onion", "Groundnut", "Mustard", "Chilli", "Bajra", "Jowar"]
SOILS = ["Sandy", "Loamy", "Clay", "Silt", "Black", "Red", "Alluvial"]
IRRIGATION = ["Flood", "Drip", "Sprinkler", "Furrow", "Rainfed"]
STAGES = ["early", "mid", "late"]


@dataclass
class FeatureSpec:
    name: str
    kind: str                                  # "numeric" | "categorical"
    default: float | str = 0.0
    vocab: Optional[list[str]] = None
    lo: float = 0.0                            # normalise range for numeric
    hi: float = 1.0
    getter: Optional[Callable] = field(default=None, repr=False)


def _est(e, attr="value", default=0.0):
    return getattr(e, attr) if e is not None else default


# The versioned feature set. Adding a feature = new version, never mutate v1.
FEATURE_SET_V1: list[FeatureSpec] = [
    FeatureSpec("crop", "categorical", "Rice", CROPS, getter=lambda s: s.crop),
    FeatureSpec("soil_type", "categorical", "Loamy", SOILS, getter=lambda s: s.soil_type),
    FeatureSpec("irrigation_method", "categorical", "Flood", IRRIGATION,
                getter=lambda s: s.irrigation_method),
    FeatureSpec("growth_stage", "categorical", "mid", STAGES, getter=lambda s: s.growth_stage),
    FeatureSpec("days_since_planting", "numeric", 30, lo=0, hi=200,
                getter=lambda s: s.days_since_planting),
    FeatureSpec("land_acres", "numeric", 1.0, lo=0, hi=20, getter=lambda s: s.land_acres),
    FeatureSpec("lat", "numeric", 20.5, lo=6, hi=37, getter=lambda s: s.lat),
    FeatureSpec("lng", "numeric", 78.9, lo=68, hi=98, getter=lambda s: s.lng),
    FeatureSpec("soil_moisture", "numeric", 60, lo=0, hi=100,
                getter=lambda s: _est(s.soil_moisture)),
    FeatureSpec("soil_moisture_sigma", "numeric", 12, lo=0, hi=40,
                getter=lambda s: _est(s.soil_moisture, "sigma", 12)),
    FeatureSpec("water_deficit", "numeric", 0, lo=0, hi=120,
                getter=lambda s: _est(s.water_deficit)),
    FeatureSpec("crop_stress", "numeric", 0.2, lo=0, hi=1,
                getter=lambda s: _est(s.crop_stress)),
    FeatureSpec("expected_yield_frac", "numeric", 0.9, lo=0, hi=1,
                getter=lambda s: _est(s.expected_yield_frac)),
    FeatureSpec("temp_c", "numeric", 30, lo=0, hi=50, getter=lambda s: _est(s.temp_c, default=30)),
    FeatureSpec("rain_prob_pct", "numeric", 10, lo=0, hi=100,
                getter=lambda s: _est(s.rain_prob_pct, default=10)),
    FeatureSpec("forecast_rain_mm", "numeric", 1, lo=0, hi=80,
                getter=lambda s: _est(s.forecast_rain_mm)),
    FeatureSpec("disease_top_prob", "numeric", 0, lo=0, hi=1,
                getter=lambda s: s.disease.top[1] if s.disease.probs else 0.0),
    FeatureSpec("disease_unknown_mass", "numeric", 1, lo=0, hi=1,
                getter=lambda s: s.disease.unknown_mass),
]


def assemble(state) -> dict[str, float | str]:
    """Extract the raw (human-readable) feature dict from a FarmState."""
    out: dict[str, float | str] = {}
    for spec in FEATURE_SET_V1:
        try:
            v = spec.getter(state) if spec.getter else spec.default
        except Exception:
            v = spec.default
        out[spec.name] = v if v is not None else spec.default
    return out


def _norm(x: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return 0.0
    return max(0.0, min(1.0, (float(x) - lo) / (hi - lo)))


def _onehot(value: str, vocab: list[str]) -> list[float]:
    vec = [0.0] * (len(vocab) + 1)               # +1 = "other" bucket
    try:
        vec[vocab.index(value)] = 1.0
    except (ValueError, TypeError):
        vec[-1] = 1.0
    return vec


def _vector_names() -> list[str]:
    names: list[str] = []
    for spec in FEATURE_SET_V1:
        if spec.kind == "categorical" and spec.vocab is not None:
            names += [f"{spec.name}={v}" for v in spec.vocab] + [f"{spec.name}=other"]
        else:
            names.append(spec.name)
    return names


VECTOR_NAMES: list[str] = _vector_names()


def vectorize(features: dict[str, float | str]) -> list[float]:
    """Fixed-order normalised float vector. Length == len(VECTOR_NAMES)."""
    vec: list[float] = []
    for spec in FEATURE_SET_V1:
        val = features.get(spec.name, spec.default)
        if spec.kind == "categorical" and spec.vocab is not None:
            vec += _onehot(str(val), spec.vocab)
        else:
            vec.append(_norm(val, spec.lo, spec.hi))
    return vec
