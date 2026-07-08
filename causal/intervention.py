"""
causal/intervention.py — Intervention Analysis (rung 2: do-calculus).

Answers "what would happen if we DID X?" by cutting X's incoming mechanism,
setting it, and propagating through the structural equations. Beyond a single
do(), it computes **dose-response curves** (yield vs irrigation level) and finds
the intervention value that best improves an outcome — the actionable core of
"what would happen if irrigation changed / fertilizer was delayed".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from causal.scm import StructuralCausalModel


@dataclass
class InterventionResult:
    outcome: str
    baseline: float
    interventions: list[dict[str, Any]] = field(default_factory=list)  # {do, value, delta}

    def best(self) -> Optional[dict[str, Any]]:
        rated = [i for i in self.interventions if i.get("value") is not None]
        return max(rated, key=lambda i: i["value"]) if rated else None


class InterventionAnalysis:
    def __init__(self, scm: StructuralCausalModel) -> None:
        self.scm = scm

    def do(self, context: dict[str, float], intervention: dict[str, float],
           outcome: str) -> dict[str, float]:
        return self.scm.evaluate(context, do=intervention)

    def compare(self, context: dict[str, float], *, outcome: str,
                a: dict[str, float], b: dict[str, float]) -> dict[str, Any]:
        va = self.scm.evaluate(context, do=a)[outcome]
        vb = self.scm.evaluate(context, do=b)[outcome]
        return {"outcome": outcome, "do_a": a, "do_b": b,
                "value_a": round(va, 4), "value_b": round(vb, 4),
                "effect_b_minus_a": round(vb - va, 4)}

    def dose_response(self, context: dict[str, float], *, var: str,
                      values: list[float], outcome: str) -> InterventionResult:
        baseline = self.scm.evaluate(context)[outcome]
        rows = []
        for x in values:
            y = self.scm.evaluate(context, do={var: x})[outcome]
            rows.append({"do": {var: x}, "level": x, "value": round(y, 4),
                         "delta": round(y - baseline, 4)})
        return InterventionResult(outcome=outcome, baseline=round(baseline, 4),
                                  interventions=rows)

    def optimal(self, context: dict[str, float], *, var: str,
                candidates: list[float], outcome: str) -> dict[str, Any]:
        dr = self.dose_response(context, var=var, values=candidates, outcome=outcome)
        best = dr.best()
        return {"var": var, "baseline": dr.baseline, "best_level": best["level"],
                "best_value": best["value"], "gain": best["delta"],
                "curve": dr.interventions}
