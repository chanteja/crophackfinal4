"""
validation/metrics/agronomic.py — the metrics that matter to a farmer.

Impact, not just accuracy: **yield improvement** (treatment vs control uplift),
**water savings** (litres/percent saved), and **ROI** (net benefit per rupee of
cost). Each returns the effect plus a normal-approximation 95% confidence
interval, so claims like "+11% yield" always come with uncertainty. Field-trial
significance (p-values) is layered on in ``field_trial.py``.
"""

from __future__ import annotations

import math
import statistics
from typing import Any, Optional


def _mean_ci(values: list[float]) -> tuple[float, float]:
    n = len(values)
    if n < 2:
        return (values[0] if values else 0.0, 0.0)
    m = statistics.fmean(values)
    se = statistics.pstdev(values) / math.sqrt(n)
    return m, 1.96 * se


def yield_improvement(treatment: list[float], control: list[float]) -> dict[str, Any]:
    mt, ht = _mean_ci(treatment)
    mc, hc = _mean_ci(control)
    abs_gain = mt - mc
    pct = (abs_gain / mc * 100.0) if mc else 0.0
    half = math.sqrt(ht ** 2 + hc ** 2)
    return {"treatment_mean": round(mt, 4), "control_mean": round(mc, 4),
            "absolute_gain": round(abs_gain, 4),
            "pct_improvement": round(pct, 2),
            "ci95": [round(abs_gain - half, 4), round(abs_gain + half, 4)],
            "n_treatment": len(treatment), "n_control": len(control)}


def water_savings(treatment_litres: list[float],
                  control_litres: list[float]) -> dict[str, Any]:
    mt, ht = _mean_ci(treatment_litres)
    mc, hc = _mean_ci(control_litres)
    saved = mc - mt
    pct = (saved / mc * 100.0) if mc else 0.0
    half = math.sqrt(ht ** 2 + hc ** 2)
    return {"treatment_mean_l": round(mt, 2), "control_mean_l": round(mc, 2),
            "litres_saved": round(saved, 2), "pct_saved": round(pct, 2),
            "ci95": [round(saved - half, 2), round(saved + half, 2)]}


def roi(extra_revenue: list[float], extra_cost: list[float]) -> dict[str, Any]:
    """ROI = net benefit / cost, per plot then averaged (guards divide-by-zero)."""
    rows = []
    for rev, cost in zip(extra_revenue, extra_cost):
        if cost and cost > 0:
            rows.append((rev - cost) / cost)
        elif rev > 0:
            rows.append(float("inf"))
    finite = [r for r in rows if math.isfinite(r)]
    m, h = _mean_ci(finite) if finite else (0.0, 0.0)
    net = [rev - cost for rev, cost in zip(extra_revenue, extra_cost)]
    return {"roi_ratio": round(m, 3), "roi_pct": round(m * 100, 1),
            "mean_net_benefit": round(statistics.fmean(net), 2) if net else 0.0,
            "ci95": [round(m - h, 3), round(m + h, 3)], "n": len(finite)}


def agronomic_report(*, yield_treatment: list[float], yield_control: list[float],
                     water_treatment: list[float], water_control: list[float],
                     extra_revenue: Optional[list[float]] = None,
                     extra_cost: Optional[list[float]] = None) -> dict[str, Any]:
    out = {"yield_improvement": yield_improvement(yield_treatment, yield_control),
           "water_savings": water_savings(water_treatment, water_control)}
    if extra_revenue is not None and extra_cost is not None:
        out["roi"] = roi(extra_revenue, extra_cost)
    return out
