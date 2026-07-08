"""
causal/rootcause.py — Root Cause Analysis via counterfactual attribution.

"WHAT CAUSED this low yield?" We don't correlate — we *repair and re-run*. For
each candidate cause we ask the counterfactual: had this cause been at a healthy
baseline (with everything else about THIS farm held fixed via abduction), how
much would the outcome have improved? The causes whose repair recovers the most
outcome are the root causes, ranked. The single highest is the *but-for* cause.
Each is reported with the causal chain that carries it to the outcome.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from causal.counterfactual import CounterfactualEngine
from causal.scm import StructuralCausalModel

# healthy baselines a controllable/observed cause "should" have
HEALTHY_BASELINE = {
    "irrigation_mm": 40.0, "fertilizer_delay_days": 0.0, "rain_mm": 25.0,
    "temp_c": 28.0, "humidity_pct": 55.0, "start_moisture_pct": 65.0,
    "water_stress": 0.0, "nutrient_adequacy": 1.0, "disease_severity": 0.0,
    "soil_moisture": 70.0,
}

DEFAULT_CANDIDATES = ["irrigation_mm", "fertilizer_delay_days", "rain_mm",
                      "temp_c", "humidity_pct", "water_stress",
                      "nutrient_adequacy", "disease_severity"]


@dataclass
class RootCause:
    cause: str
    current_value: Optional[float]
    healthy_value: float
    attributable_gain: float          # outcome improvement if repaired
    path: list[str] = field(default_factory=list)
    share: float = 0.0                # normalised share of total explained gain


@dataclass
class RootCauseReport:
    outcome: str
    factual: float
    causes: list[RootCause] = field(default_factory=list)

    @property
    def but_for(self) -> Optional[RootCause]:
        return self.causes[0] if self.causes else None

    def to_dict(self) -> dict[str, Any]:
        return {"outcome": self.outcome, "factual": self.factual,
                "but_for_cause": self.but_for.cause if self.but_for else None,
                "causes": [c.__dict__ for c in self.causes]}


class RootCauseAnalyzer:
    def __init__(self, scm: StructuralCausalModel) -> None:
        self.scm = scm
        self.cf = CounterfactualEngine(scm)

    def analyze(self, observed: dict[str, float], *, outcome: str = "yield",
                candidates: Optional[list[str]] = None,
                baselines: Optional[dict[str, float]] = None,
                min_gain: float = 0.005) -> RootCauseReport:
        candidates = candidates or DEFAULT_CANDIDATES
        baselines = {**HEALTHY_BASELINE, **(baselines or {})}
        factual = float(observed.get(outcome,
                                     self.scm.counterfactual(observed, do={})[outcome]))
        found: list[RootCause] = []
        for cause in candidates:
            if cause == outcome or cause not in self.scm.graph.nodes:
                continue
            healthy = baselines.get(cause)
            if healthy is None:
                continue
            cur = observed.get(cause)
            # only repair a cause that is actually worse than healthy in effect;
            # counterfactual measures the true propagated gain.
            gain = self.cf.query(observed, do={cause: healthy},
                                 outcome=outcome).delta
            if gain > min_gain:
                paths = self.scm.graph.directed_paths(cause, outcome)
                found.append(RootCause(cause=cause, current_value=cur,
                                       healthy_value=healthy,
                                       attributable_gain=round(gain, 4),
                                       path=paths[0] if paths else [cause, outcome]))
        found.sort(key=lambda c: c.attributable_gain, reverse=True)
        total = sum(c.attributable_gain for c in found) or 1.0
        for c in found:
            c.share = round(c.attributable_gain / total, 4)
        return RootCauseReport(outcome=outcome, factual=round(factual, 4), causes=found)
