"""
validation/metrics/calibration.py — confidence calibration metrics.

A model that says "80% confident" should be right ~80% of the time. This module
quantifies that: Expected and Maximum Calibration Error (ECE/MCE) over
equal-width confidence bins, the Brier score, and a reliability diagram
(confidence vs observed accuracy per bin) for the dashboard. Reuses the V22
online-calibration philosophy; here it is a measurement, not a fix.
"""

from __future__ import annotations

from typing import Any


def brier_score(probs: list[float], outcomes: list[int]) -> float:
    if not probs:
        return 0.0
    return round(sum((p - y) ** 2 for p, y in zip(probs, outcomes)) / len(probs), 6)


def reliability_bins(probs: list[float], outcomes: list[int],
                     n_bins: int = 10) -> list[dict[str, Any]]:
    bins: dict[int, list[tuple[float, int]]] = {}
    for p, y in zip(probs, outcomes):
        b = min(n_bins - 1, max(0, int(p * n_bins)))
        bins.setdefault(b, []).append((p, y))
    rows = []
    for b in range(n_bins):
        items = bins.get(b, [])
        if not items:
            rows.append({"bin": b, "range": [round(b / n_bins, 2), round((b + 1) / n_bins, 2)],
                         "n": 0, "confidence": None, "accuracy": None, "gap": None})
            continue
        conf = sum(p for p, _ in items) / len(items)
        acc = sum(y for _, y in items) / len(items)
        rows.append({"bin": b, "range": [round(b / n_bins, 2), round((b + 1) / n_bins, 2)],
                     "n": len(items), "confidence": round(conf, 4),
                     "accuracy": round(acc, 4), "gap": round(abs(conf - acc), 4)})
    return rows


def ece(probs: list[float], outcomes: list[int], n_bins: int = 10) -> float:
    rows = reliability_bins(probs, outcomes, n_bins)
    total = sum(r["n"] for r in rows) or 1
    return round(sum(r["n"] / total * r["gap"] for r in rows if r["n"]), 4)


def mce(probs: list[float], outcomes: list[int], n_bins: int = 10) -> float:
    rows = reliability_bins(probs, outcomes, n_bins)
    gaps = [r["gap"] for r in rows if r["n"]]
    return round(max(gaps), 4) if gaps else 0.0


def calibration_report(probs: list[float], outcomes: list[int],
                       n_bins: int = 10) -> dict[str, Any]:
    return {"n": len(probs), "brier": brier_score(probs, outcomes),
            "ece": ece(probs, outcomes, n_bins), "mce": mce(probs, outcomes, n_bins),
            "reliability": reliability_bins(probs, outcomes, n_bins),
            "mean_confidence": round(sum(probs) / len(probs), 4) if probs else 0.0,
            "observed_accuracy": round(sum(outcomes) / len(outcomes), 4) if outcomes else 0.0}
