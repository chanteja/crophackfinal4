"""
causal/counterfactual.py — Counterfactual Reasoning (rung 3).

"Given what actually happened on THIS farm, what WOULD have happened if we had
acted differently?" Executes Pearl's three steps — abduction (infer the farm's
latent factors from the observed record), action (apply the hypothetical do),
prediction (re-run with those latent factors held fixed) — and returns the
factual vs counterfactual outcome with a plain-language narrative.

Also computes causal *attribution* for a specific factor: how much of the
observed outcome is explained by it, via the counterfactual where that factor is
set to a healthy baseline.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from causal.scm import StructuralCausalModel


@dataclass
class CounterfactualResult:
    outcome: str
    factual: float
    counterfactual: float
    delta: float
    intervention: dict[str, float]
    narrative: str


class CounterfactualEngine:
    def __init__(self, scm: StructuralCausalModel) -> None:
        self.scm = scm

    def query(self, observed: dict[str, float], *, do: dict[str, float],
              outcome: str) -> CounterfactualResult:
        factual = float(observed.get(outcome,
                                     self.scm.counterfactual(observed, do={})[outcome]))
        cf = self.scm.counterfactual(observed, do=do)[outcome]
        delta = round(cf - factual, 4)
        change = ", ".join(f"{k}={v}" for k, v in do.items())
        direction = "higher" if delta > 0 else ("lower" if delta < 0 else "unchanged")
        narrative = (f"Actual {outcome} was {factual:.3f}. Had {change}, "
                     f"{outcome} would have been {cf:.3f} "
                     f"({abs(delta):.3f} {direction}).")
        return CounterfactualResult(outcome=outcome, factual=round(factual, 4),
                                    counterfactual=round(cf, 4), delta=delta,
                                    intervention=do, narrative=narrative)

    def attribution(self, observed: dict[str, float], *, factor: str,
                    healthy_value: float, outcome: str) -> dict[str, Any]:
        """How much of the observed outcome shortfall is attributable to `factor`?
        = counterfactual(outcome | do(factor=healthy)) − factual(outcome)."""
        res = self.query(observed, do={factor: healthy_value}, outcome=outcome)
        return {"factor": factor, "healthy_value": healthy_value,
                "outcome": outcome, "factual": res.factual,
                "counterfactual_if_healthy": res.counterfactual,
                "attributable_change": res.delta}
