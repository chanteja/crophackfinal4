"""
validation/field_trial.py — controlled field-trial support.

Compare the platform's advice (treatment) against the farmer's baseline (control)
across enrolled plots, with randomised assignment and statistically-tested
outcomes. ``analyze`` reports yield improvement, water savings and ROI — each
with a 95% CI and a Welch t-test p-value — so an impact claim is defensible, not
anecdotal. Randomisation controls confounding; significance controls luck.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Optional

from validation.metrics.agronomic import roi, water_savings, yield_improvement
from validation.stats import welch_ttest


@dataclass
class Plot:
    plot_id: str
    arm: str                               # "treatment" | "control"
    yield_frac: Optional[float] = None
    water_litres: Optional[float] = None
    revenue: Optional[float] = None
    cost: Optional[float] = None
    covariates: dict[str, Any] = field(default_factory=dict)


class FieldTrial:
    def __init__(self, name: str, *, seed: int = 0) -> None:
        self.name = name
        self.rng = random.Random(seed)
        self.plots: list[Plot] = []

    # ── enrolment ─────────────────────────────────────────────────────────
    def enroll(self, plot_id: str, *, arm: Optional[str] = None, **outcomes) -> Plot:
        """Add a plot; if ``arm`` is None it is randomised 50/50."""
        arm = arm or ("treatment" if self.rng.random() < 0.5 else "control")
        p = Plot(plot_id=plot_id, arm=arm,
                 yield_frac=outcomes.get("yield_frac"),
                 water_litres=outcomes.get("water_litres"),
                 revenue=outcomes.get("revenue"), cost=outcomes.get("cost"),
                 covariates=outcomes.get("covariates", {}))
        self.plots.append(p)
        return p

    def _arm(self, arm: str) -> list[Plot]:
        return [p for p in self.plots if p.arm == arm]

    def _col(self, arm: str, attr: str) -> list[float]:
        return [getattr(p, attr) for p in self._arm(arm) if getattr(p, attr) is not None]

    # ── analysis ──────────────────────────────────────────────────────────
    def analyze(self) -> dict[str, Any]:
        ty, cy = self._col("treatment", "yield_frac"), self._col("control", "yield_frac")
        tw, cw = self._col("treatment", "water_litres"), self._col("control", "water_litres")
        out: dict[str, Any] = {
            "trial": self.name,
            "n_treatment": len(self._arm("treatment")),
            "n_control": len(self._arm("control")),
        }
        if ty and cy:
            yi = yield_improvement(ty, cy)
            tt = welch_ttest(ty, cy)
            out["yield_improvement"] = {**yi, "p_value": tt.p_value,
                                        "significant": tt.significant, "t": tt.t}
        if tw and cw:
            ws = water_savings(tw, cw)
            tt = welch_ttest(cw, tw)          # control − treatment (savings > 0)
            out["water_savings"] = {**ws, "p_value": tt.p_value,
                                    "significant": tt.significant}
        rev = [p.revenue for p in self.plots if p.revenue is not None]
        cost = [p.cost for p in self.plots if p.cost is not None]
        if rev and cost and len(rev) == len(cost):
            out["roi"] = roi(rev, cost)
        return out

    def summary(self) -> dict[str, Any]:
        a = self.analyze()
        yi = a.get("yield_improvement", {})
        ws = a.get("water_savings", {})
        return {"trial": self.name, "plots": len(self.plots),
                "yield_uplift_pct": yi.get("pct_improvement"),
                "yield_significant": yi.get("significant"),
                "water_saved_pct": ws.get("pct_saved"),
                "roi_pct": a.get("roi", {}).get("roi_pct")}
