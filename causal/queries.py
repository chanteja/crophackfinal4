"""
causal/queries.py — the causal question-answering layer.

Turns the SCM machinery into the four questions the product must answer:

    why(outcome)                     → root-cause explanation + fix
    what_caused(variable)            → attribution for any variable
    what_if_irrigation(Δ)            → counterfactual on THIS farm
    what_if_fertilizer_delay(days)   → counterfactual on THIS farm

Every answer carries both a machine-readable structure and a plain-language
narrative, and — where a controllable cause exists — a concrete recommended
intervention with its estimated effect.
"""

from __future__ import annotations

from typing import Any, Optional

from causal.counterfactual import CounterfactualEngine
from causal.intervention import InterventionAnalysis
from causal.rootcause import HEALTHY_BASELINE, RootCauseAnalyzer
from causal.scm import StructuralCausalModel

CONTROLLABLE = {"irrigation_mm", "fertilizer_delay_days"}


class CausalQA:
    def __init__(self, scm: StructuralCausalModel) -> None:
        self.scm = scm
        self.rca = RootCauseAnalyzer(scm)
        self.cf = CounterfactualEngine(scm)
        self.ia = InterventionAnalysis(scm)

    def _observed(self, context: dict, overrides: Optional[dict]) -> dict:
        obs = self.scm.evaluate(context)
        if overrides:
            obs = {**obs, **overrides}        # inject measured reality (→ abduction)
        return obs

    # ── WHY is <outcome> what it is? ──────────────────────────────────────
    def why(self, context: dict, *, outcome: str = "yield",
            overrides: Optional[dict] = None) -> dict[str, Any]:
        obs = self._observed(context, overrides)
        report = self.rca.analyze(obs, outcome=outcome)
        rec = self._recommend(obs, report, outcome)
        top = report.but_for
        if top is None:
            answer = f"{outcome} = {report.factual:.3f}; no dominant cause found."
        else:
            chain = " → ".join(top.path)
            answer = (f"{outcome} is {report.factual:.3f}. The biggest cause is "
                      f"'{top.cause}' ({top.share*100:.0f}% of the recoverable "
                      f"shortfall), acting through {chain}.")
            if rec:
                answer += (f" Recommended fix: set {rec['cause']} to "
                           f"{rec['healthy_value']} → {outcome} ≈ "
                           f"{rec['projected']:.3f} (+{rec['gain']:.3f}).")
        return {"question": f"Why is {outcome} at this level?", "answer": answer,
                "factual": report.factual, "root_causes": report.to_dict()["causes"],
                "but_for_cause": report.to_dict()["but_for_cause"],
                "recommended_intervention": rec}

    # ── WHAT CAUSED <variable>? ───────────────────────────────────────────
    def what_caused(self, context: dict, variable: str, *,
                    overrides: Optional[dict] = None) -> dict[str, Any]:
        return self.why(context, outcome=variable, overrides=overrides)

    # ── WHAT IF irrigation changed? ───────────────────────────────────────
    def what_if_irrigation(self, context: dict, new_irrigation_mm: float, *,
                           outcome: str = "yield",
                           overrides: Optional[dict] = None) -> dict[str, Any]:
        obs = self._observed(context, overrides)
        res = self.cf.query(obs, do={"irrigation_mm": new_irrigation_mm}, outcome=outcome)
        curve = self.ia.dose_response(
            context, var="irrigation_mm",
            values=[0, 10, 20, 30, 40, 50, 60], outcome=outcome)
        return {"question": f"What would happen to {outcome} "
                            f"if irrigation = {new_irrigation_mm}mm?",
                "answer": res.narrative, "factual": res.factual,
                "counterfactual": res.counterfactual, "delta": res.delta,
                "dose_response": curve.interventions}

    # ── WHAT IF fertilizer was delayed? ───────────────────────────────────
    def what_if_fertilizer_delay(self, context: dict, delay_days: float, *,
                                 outcome: str = "yield",
                                 overrides: Optional[dict] = None) -> dict[str, Any]:
        obs = self._observed(context, overrides)
        res = self.cf.query(obs, do={"fertilizer_delay_days": delay_days},
                            outcome=outcome)
        curve = self.ia.dose_response(
            context, var="fertilizer_delay_days",
            values=[0, 5, 10, 15, 20, 30], outcome=outcome)
        return {"question": f"What would happen to {outcome} "
                            f"if fertilizer were delayed {delay_days} days?",
                "answer": res.narrative, "factual": res.factual,
                "counterfactual": res.counterfactual, "delta": res.delta,
                "dose_response": curve.interventions}

    def what_if(self, context: dict, do: dict, *, outcome: str = "yield",
                overrides: Optional[dict] = None) -> dict[str, Any]:
        obs = self._observed(context, overrides)
        res = self.cf.query(obs, do=do, outcome=outcome)
        return {"question": f"What would happen to {outcome} if {do}?",
                "answer": res.narrative, "factual": res.factual,
                "counterfactual": res.counterfactual, "delta": res.delta}

    # ── recommended controllable fix ──────────────────────────────────────
    def _recommend(self, obs, report, outcome) -> Optional[dict[str, Any]]:
        for c in report.causes:
            if c.cause in CONTROLLABLE:
                proj = self.cf.query(obs, do={c.cause: c.healthy_value},
                                     outcome=outcome).counterfactual
                return {"cause": c.cause, "healthy_value": c.healthy_value,
                        "gain": c.attributable_gain, "projected": proj}
        return None
