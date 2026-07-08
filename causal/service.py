"""
causal/service.py — CausalEngine composition root.

Builds an agronomic SCM for a given farm configuration and exposes the full
causal API (predict / intervene / counterfactual / why / what-if / ATE / root
cause). Context builders map a V20 FarmState or a V23 live TwinState onto the
SCM's exogenous inputs, so causal reasoning runs on the same reality as the rest
of the platform.
"""

from __future__ import annotations

import random
from typing import Any, Optional

from causal.effects import TreatmentEffectEstimator
from causal.queries import CausalQA
from causal.rootcause import RootCauseAnalyzer
from causal.scm_agri import build_agri_scm, context_from


class CausalEngine:
    def __init__(self, *, crop="Rice", soil_type="Loamy", stage="mid",
                 lat=20.59, horizon_days=7) -> None:
        self.scm = build_agri_scm(crop=crop, soil_type=soil_type, stage=stage,
                                  lat=lat, horizon_days=horizon_days)
        self.qa = CausalQA(self.scm)
        self.rca = RootCauseAnalyzer(self.scm)
        self.effects = TreatmentEffectEstimator(self.scm)

    # ── passthroughs ──────────────────────────────────────────────────────
    def predict(self, **exogenous) -> dict[str, float]:
        return {k: round(v, 4) for k, v in
                self.scm.evaluate(context_from(**exogenous)).items()}

    def why(self, *, outcome="yield", overrides=None, **exogenous):
        return self.qa.why(context_from(**exogenous), outcome=outcome, overrides=overrides)

    def what_caused(self, variable: str, *, overrides=None, **exogenous):
        return self.qa.what_caused(context_from(**exogenous), variable, overrides=overrides)

    def what_if_irrigation(self, new_irrigation_mm: float, *, outcome="yield",
                           overrides=None, **exogenous):
        return self.qa.what_if_irrigation(context_from(**exogenous), new_irrigation_mm,
                                          outcome=outcome, overrides=overrides)

    def what_if_fertilizer_delay(self, delay_days: float, *, outcome="yield",
                                 overrides=None, **exogenous):
        return self.qa.what_if_fertilizer_delay(context_from(**exogenous), delay_days,
                                                outcome=outcome, overrides=overrides)

    def root_cause(self, *, outcome="yield", overrides=None, **exogenous):
        obs = self.scm.evaluate(context_from(**exogenous))
        if overrides:
            obs = {**obs, **overrides}
        return self.rca.analyze(obs, outcome=outcome).to_dict()

    def ate(self, *, treatment: str, treat: float, control: float, outcome="yield",
            n: int = 500) -> dict[str, Any]:
        def sampler(rng: random.Random):
            return context_from(
                temp_c=rng.uniform(26, 40), rain_mm=rng.uniform(0, 25),
                humidity_pct=rng.uniform(45, 92), start_moisture_pct=rng.uniform(40, 72),
                fertilizer_delay_days=rng.choice([0, 0, 5, 10, 15]))
        est = self.effects.ate_scm(treatment=treatment, treat=treat, control=control,
                                   outcome=outcome, sampler=sampler, n=n)
        return est.__dict__

    def graph(self) -> dict[str, Any]:
        return {"nodes": self.scm.graph.nodes, "edges": self.scm.graph.edges(),
                "roots": self.scm.graph.roots(),
                "exogenous": self.scm.exogenous, "endogenous": self.scm.endogenous}

    # ── context builders ──────────────────────────────────────────────────
    @staticmethod
    def exogenous_from_twin(twin_state) -> dict[str, float]:
        s = twin_state
        return context_from(
            temp_c=s.get("temp_c"), humidity_pct=s.get("humidity_pct"),
            rain_mm=(s.get("forecast_rain_mm") or 0.0),
            irrigation_mm=0.0, start_moisture_pct=s.get("soil_moisture_pct"),
            fertilizer_delay_days=0.0)

    @staticmethod
    def config_from_twin(twin_state) -> dict[str, Any]:
        return {"crop": twin_state.crop, "soil_type": twin_state.soil_type,
                "stage": twin_state.growth_stage, "lat": twin_state.lat}
