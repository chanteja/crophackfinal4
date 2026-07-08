"""
intelligence/learning.py — Phases 9–10: Outcome Tracking + Continuous Learning.

Every recommendation is an experiment:
    prediction → farmer action → observed outcome → prediction error → update

Components:
  - OutcomeRecord scoring: Brier score for probabilistic claims, absolute
    error for point forecasts.
  - Binned probability recalibration (monotone pooled-adjacent-violators):
    a stdlib isotonic regression. Applied to disease posteriors before they
    reach the decision engine once ≥ MIN_CALIBRATION_SAMPLES outcomes exist.
  - Source trust updates: sources whose observations correlate with error
    get their trust weight decayed (bounded, slow — no thrashing).

All persistence goes through the DecisionRecord / OutcomeRecord tables
(models.py); this module is pure logic and unit-testable without a DB.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

MIN_CALIBRATION_SAMPLES = 30
TRUST_LEARNING_RATE = 0.05
TRUST_BOUNDS = (0.20, 0.98)


# ── Scoring ──────────────────────────────────────────────────────────────────

def brier(predicted_prob: float, occurred: bool) -> float:
    """Brier score for a single binary probabilistic claim (lower = better)."""
    return round((predicted_prob - (1.0 if occurred else 0.0)) ** 2, 6)


def yield_error(predicted_frac: float, actual_frac: float) -> float:
    return round(abs(predicted_frac - actual_frac), 6)


@dataclass
class OutcomeScore:
    decision_id: str
    disease_brier: float | None = None
    yield_abs_error: float | None = None
    action_followed: bool | None = None


def score_outcome(decision_id: str, *,
                  predicted_disease_prob: float | None = None,
                  disease_occurred: bool | None = None,
                  predicted_yield_frac: float | None = None,
                  actual_yield_frac: float | None = None,
                  action_followed: bool | None = None) -> OutcomeScore:
    s = OutcomeScore(decision_id=decision_id, action_followed=action_followed)
    if predicted_disease_prob is not None and disease_occurred is not None:
        s.disease_brier = brier(predicted_disease_prob, disease_occurred)
    if predicted_yield_frac is not None and actual_yield_frac is not None:
        s.yield_abs_error = yield_error(predicted_yield_frac, actual_yield_frac)
    return s


# ── Isotonic recalibration (pooled adjacent violators, stdlib) ───────────────

def fit_isotonic(pairs: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """
    pairs: (predicted_prob, observed_outcome 0/1). Returns a monotone
    piecewise-constant mapping as sorted (x, calibrated_y) knots.
    """
    if len(pairs) < MIN_CALIBRATION_SAMPLES:
        return []  # not enough data — identity mapping
    data = sorted(pairs)
    # PAV algorithm
    blocks: list[list[float]] = []  # [sum_y, n, min_x]
    for x, y in data:
        blocks.append([y, 1.0, x])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            y2, n2, x2 = blocks.pop()
            blocks[-1][0] += y2
            blocks[-1][1] += n2
    return [(b[2], round(b[0] / b[1], 4)) for b in blocks]


def calibrate(prob: float, knots: list[tuple[float, float]]) -> float:
    """Apply a fitted isotonic mapping; identity if no mapping."""
    if not knots:
        return prob
    result = knots[0][1]
    for x, y in knots:
        if prob >= x:
            result = y
        else:
            break
    return round(min(0.99, max(0.01, result)), 4)


# ── Source trust updates ─────────────────────────────────────────────────────

def update_source_trust(current: float, error_signal: float) -> float:
    """
    error_signal ∈ [-1, 1]: +1 = source consistently wrong, -1 = consistently
    right. Bounded exponential-moving update; slow by design.
    """
    updated = current - TRUST_LEARNING_RATE * error_signal
    lo, hi = TRUST_BOUNDS
    return round(min(hi, max(lo, updated)), 4)


# ── Evaluation metrics (Phase: Evaluation Engine) ────────────────────────────

@dataclass
class EvaluationReport:
    n_outcomes: int = 0
    mean_disease_brier: float | None = None
    mean_yield_error: float | None = None
    acceptance_rate: float | None = None
    calibration_bins: list[dict] = field(default_factory=list)


def evaluate(scores: list[OutcomeScore],
             prob_outcome_pairs: list[tuple[float, float]] | None = None
             ) -> EvaluationReport:
    rep = EvaluationReport(n_outcomes=len(scores))
    briers = [s.disease_brier for s in scores if s.disease_brier is not None]
    yerrs = [s.yield_abs_error for s in scores if s.yield_abs_error is not None]
    followed = [s.action_followed for s in scores if s.action_followed is not None]
    if briers:
        rep.mean_disease_brier = round(statistics.fmean(briers), 4)
    if yerrs:
        rep.mean_yield_error = round(statistics.fmean(yerrs), 4)
    if followed:
        rep.acceptance_rate = round(sum(followed) / len(followed), 4)
    if prob_outcome_pairs:
        # Reliability diagram: 10 bins of predicted vs observed frequency
        bins: dict[int, list[float]] = {}
        for p, y in prob_outcome_pairs:
            bins.setdefault(min(9, int(p * 10)), []).append(y)
        rep.calibration_bins = [
            {"bin": f"{b / 10:.1f}-{(b + 1) / 10:.1f}",
             "predicted_mid": round(b / 10 + 0.05, 2),
             "observed_freq": round(statistics.fmean(ys), 3),
             "n": len(ys)}
            for b, ys in sorted(bins.items())]
    return rep
