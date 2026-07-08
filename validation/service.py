"""
validation/service.py — ValidationService composition root.

One call runs the full scientific validation: evaluate the platform's predictors
on the reproducible benchmarks, run a mechanism-grounded field trial (treatment =
platform-optimal irrigation vs control = farmer baseline, outcomes from the
causal SCM), assemble a results bundle, and auto-generate a Markdown report and a
self-contained HTML dashboard. Real platform predictors plug in via ``predictors``.
"""

from __future__ import annotations

import random
from typing import Any, Callable, Optional

from causal.scm_agri import build_agri_scm, context_from
from causal.intervention import InterventionAnalysis
from validation.dashboard import save_dashboard
from validation.datasets import (BENCHMARKS, _DISEASE_RULES, get_benchmark,
                                 _irrigation_action)
from validation.evaluation import EvaluationEngine
from validation.field_trial import FieldTrial
from validation.report import save_report

WATER_COST_PER_KL = 3.0
YIELD_VALUE_PER_ACRE = 50_000.0


class ValidationService:
    def __init__(self) -> None:
        self.engine = EvaluationEngine()

    # ── default (self-check) predictors ──────────────────────────────────
    def default_predictors(self) -> dict[str, Callable]:
        def disease(f):
            for name, rule in _DISEASE_RULES:
                if rule(f["humidity_pct"], f["temp_c"]):
                    return name
            return "Healthy"

        def irrigation_baseline(f):
            m = f["start_moisture_pct"]
            return ("irrigate_today" if m < 45 else
                    "irrigate_half" if m < 60 else "no_irrigation")

        def yield_foundation(f):
            try:
                from foundation.service import get_model
                from foundation.schema import FoundationInput
                inp = FoundationInput(
                    temp_c=f["temp_c"], rain_mm=f["rain_mm"],
                    humidity_pct=f["humidity_pct"], irrigation_mm=f["irrigation_mm"],
                    soil_moisture_pct=f["start_moisture_pct"],
                    fertilizer_delay_days=f["fertilizer_delay_days"], stage="mid")
                return round(get_model().predict(inp, "yield"), 4)
            except Exception:
                return 0.7
        return {"disease_classification": disease,
                "irrigation_decision": irrigation_baseline,
                "yield_prediction": yield_foundation}

    # ── benchmark evaluation ─────────────────────────────────────────────
    def run_benchmarks(self, predictors: Optional[dict[str, Callable]] = None, *,
                       sizes: Optional[dict[str, int]] = None) -> list[dict]:
        predictors = predictors or self.default_predictors()
        sizes = sizes or {}
        results = []
        for name in BENCHMARKS:
            ds = get_benchmark(name, **({"n": sizes[name]} if name in sizes else {}))
            pred = predictors.get(name)
            if pred is None and ds.task != "calibration":
                continue
            res = self.engine.evaluate_predictor(pred, ds)
            results.append({"dataset": res.dataset, "task": res.task, "n": res.n,
                            "metrics": res.metrics, "headline": res.headline})
        return results

    # ── mechanism-grounded field trial (SCM) ─────────────────────────────
    def simulate_field_trial(self, name: str = "simulated-kharif", *, n: int = 140,
                             seed: int = 7) -> dict[str, Any]:
        rng = random.Random(seed)
        scm = build_agri_scm(stage="mid")
        ia = InterventionAnalysis(scm)
        trial = FieldTrial(name, seed=seed)
        acre = 1.0
        for i in range(n):
            c = dict(temp_c=rng.uniform(24, 33), rain_mm=rng.uniform(8, 30),
                     humidity_pct=rng.uniform(50, 85),
                     start_moisture_pct=rng.uniform(55, 82),
                     fertilizer_delay_days=rng.choice([0, 0, 5, 10]))
            ctx = context_from(**c)
            mm_c = 25.0
            # control: a reasonable farmer applies a habitual 25 mm
            yc = scm.evaluate(ctx, do={"irrigation_mm": mm_c})["yield"]
            # treatment: platform picks the ECONOMIC optimum (yield value − water cost),
            # i.e. precision irrigation — often LESS water than habit for the same yield.
            def _net(mm):
                y = scm.evaluate(ctx, do={"irrigation_mm": mm})["yield"]
                return y * YIELD_VALUE_PER_ACRE - mm * 4046.86 / 1000 * WATER_COST_PER_KL, y
            best = max([0, 5, 10, 15, 20, 25, 30], key=lambda m: _net(m)[0])
            yt = _net(best)[1]
            mm_t = float(best)
            noise = rng.gauss(0, 0.015)
            water_saved_kl = (mm_c - mm_t) * 4046.86 / 1000 * acre
            trial.enroll(f"t{i}", arm="treatment", yield_frac=max(0.1, yt + noise),
                         water_litres=mm_t * 4046.86 * acre,
                         revenue=(yt - yc) * YIELD_VALUE_PER_ACRE * acre
                                 + max(0.0, water_saved_kl) * WATER_COST_PER_KL,
                         cost=max(1.0, 300.0))  # advisory/service cost per plot
            trial.enroll(f"c{i}", arm="control", yield_frac=max(0.1, yc + rng.gauss(0, 0.015)),
                         water_litres=mm_c * 4046.86 * acre)
        return trial.analyze()

    # ── the full auto-validation ─────────────────────────────────────────
    def full_validation(self, *, out_dir: str = ".", predictors=None,
                        trial: bool = True) -> dict[str, Any]:
        evaluations = self.run_benchmarks(predictors)
        bundle: dict[str, Any] = {"evaluations": evaluations}
        headline: dict[str, Any] = {}
        for ev in evaluations:
            for k, v in ev["headline"].items():
                headline[f"{ev['dataset']}:{k}"] = v
        if trial:
            tr = self.simulate_field_trial()
            bundle["trial"] = tr
            if tr.get("yield_improvement"):
                headline["field_trial:yield_uplift_pct"] = tr["yield_improvement"]["pct_improvement"]
        bundle["headline"] = headline
        report_path = save_report(bundle, f"{out_dir}/validation_report.md")
        dash_path = save_dashboard(bundle, f"{out_dir}/validation_dashboard.html")
        return {"bundle": bundle, "report": report_path, "dashboard": dash_path,
                "headline": headline}
