"""
agrilearn/drift/feature_drift.py — covariate (feature) drift via PSI.

The world changes under the model: a new season, a new district onboarding, a
sensor firmware change. Feature drift detection compares the *current* feature
distribution against a *reference* distribution frozen at the last model
promotion, per feature, using the Population Stability Index:

    PSI = Σ (cur_frac − ref_frac) · ln(cur_frac / ref_frac)

Rule-of-thumb thresholds: <0.1 stable, 0.1–0.25 moderate, >0.25 significant.
A significant shift is a *trigger* for retraining (handled by the scheduler),
not an automatic model change — drift means "re-examine", not "panic".
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional

from agrilearn.feature_store.registry import VECTOR_NAMES

_N_BINS = 10
_EPS = 1e-4


def _histogram(values: list[float], n_bins: int = _N_BINS) -> list[float]:
    """Fraction of mass in each [0,1] bin (features are normalised to [0,1])."""
    counts = [0.0] * n_bins
    for v in values:
        b = min(n_bins - 1, max(0, int(v * n_bins)))
        counts[b] += 1.0
    total = sum(counts) or 1.0
    return [c / total for c in counts]


def psi(reference: list[float], current: list[float]) -> float:
    ref = _histogram(reference)
    cur = _histogram(current)
    score = 0.0
    for r, c in zip(ref, cur):
        r = max(_EPS, r)
        c = max(_EPS, c)
        score += (c - r) * math.log(c / r)
    return round(score, 4)


@dataclass
class DriftResult:
    drifted: bool
    max_psi: float
    mean_psi: float
    per_feature: dict[str, float] = field(default_factory=dict)
    top: list[tuple[str, float]] = field(default_factory=list)


class FeatureDriftDetector:
    def __init__(self, threshold: float = 0.25) -> None:
        self.threshold = threshold

    def build_reference(self, vectors: list[list[float]]) -> dict[str, list[float]]:
        """Freeze a per-feature reference distribution (column-wise)."""
        if not vectors:
            return {}
        return {VECTOR_NAMES[i]: [row[i] for row in vectors]
                for i in range(len(VECTOR_NAMES))}

    def detect(self, reference: dict[str, list[float]],
               current_vectors: list[list[float]]) -> DriftResult:
        if not reference or not current_vectors:
            return DriftResult(False, 0.0, 0.0)
        per: dict[str, float] = {}
        for i, name in enumerate(VECTOR_NAMES):
            ref = reference.get(name)
            if not ref:
                continue
            cur = [row[i] for row in current_vectors]
            per[name] = psi(ref, cur)
        if not per:
            return DriftResult(False, 0.0, 0.0)
        vals = list(per.values())
        top = sorted(per.items(), key=lambda kv: kv[1], reverse=True)[:5]
        max_psi = max(vals)
        return DriftResult(drifted=max_psi >= self.threshold,
                           max_psi=round(max_psi, 4),
                           mean_psi=round(sum(vals) / len(vals), 4),
                           per_feature=per, top=top)
