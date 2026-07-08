"""
agrilearn/outcome/training.py — batch parameter learning (the nightly refit).

Consumes every banked LearningEvent that has a reward and refits the scoped
learned parameters that replace the V20 static constants:

  • calibration.disease   isotonic map from (predicted_prob, disease_occurred)
  • disease_prior         empirical incidence per disease, scoped by crop/region
  • stress_threshold.<s>  moisture level at which yield actually degrades
  • ky_yield_response     bias correction between predicted and actual yield
  • source_trust.weather_api   from rain forecast error

Each learner is guarded by a minimum-sample count and only writes a scoped
override once the niche has earned statistical weight — so learning is
monotone-in-evidence and never destabilises a thin slice. The report is fully
auditable: what changed, in which scope, on how many observations.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from agrilearn.params.calibration import IsotonicCalibrator
from agrilearn.params.param_store import ParamStore
from agrilearn.repositories.base import LearningEvent, PlatformRepo

MIN_CALIBRATION = 30
MIN_PRIOR = 15
MIN_THRESHOLD = 20
MIN_KY = 20
MIN_TRUST = 20


@dataclass
class TrainingReport:
    n_events: int = 0
    updates: list[dict[str, Any]] = field(default_factory=list)

    def add(self, name: str, scope: str, value: Any, n: int) -> None:
        self.updates.append({"param": name, "scope": scope,
                             "n_observations": n,
                             "value": value if not isinstance(value, list)
                             else f"<{len(value)} knots>"})


def _scoped_groups(events: list[LearningEvent]) -> dict[str, list[LearningEvent]]:
    """global + crop:X + district:Y buckets (an event appears in each it fits)."""
    groups: dict[str, list[LearningEvent]] = defaultdict(list)
    for ev in events:
        groups["global"].append(ev)
        crop = ev.context.get("crop")
        district = ev.context.get("district")
        if crop:
            groups[f"crop:{crop}"].append(ev)
        if district and district != "Other":
            groups[f"district:{district}"].append(ev)
    return groups


class TrainingPipeline:
    def __init__(self, repo: PlatformRepo, params: ParamStore) -> None:
        self.repo = repo
        self.params = params

    def run(self) -> TrainingReport:
        events = self.repo.unconsumed_events()
        report = TrainingReport(n_events=len(events))
        if not events:
            return report

        for scope, evs in _scoped_groups(events).items():
            self._fit_calibration(scope, evs, report)
            self._fit_disease_prior(scope, evs, report)
            self._fit_stress_thresholds(scope, evs, report)
            self._fit_ky(scope, evs, report)
            self._fit_weather_trust(scope, evs, report)

        self.repo.mark_consumed([e.id for e in events])
        return report

    # ── learners ──────────────────────────────────────────────────────────
    def _fit_calibration(self, scope, evs, report):
        pairs = [(float(e.predicted.get("disease_prob", 0.0)),
                  1.0 if e.outcome.get("disease_occurred") else 0.0)
                 for e in evs
                 if e.predicted.get("disease_prob") is not None
                 and e.outcome.get("disease_occurred") is not None]
        if len(pairs) < MIN_CALIBRATION:
            return
        cal = IsotonicCalibrator().fit(pairs)
        if cal.knots:
            self.params.set("calibration.disease", scope, cal.knots, len(pairs))
            report.add("calibration.disease", scope, cal.knots, len(pairs))

    def _fit_disease_prior(self, scope, evs, report):
        incid: dict[str, int] = defaultdict(int)
        n = 0
        for e in evs:
            if e.outcome.get("disease_occurred") is not None:
                n += 1
                if e.outcome.get("disease_occurred") and e.outcome.get("disease_observed"):
                    incid[e.outcome["disease_observed"]] += 1
        if n < MIN_PRIOR or not incid:
            return
        prior = {dz: round(min(0.35, c / n), 4) for dz, c in incid.items()}
        self.params.set("disease_prior", scope, prior, n)
        report.add("disease_prior", scope, prior, n)

    def _fit_stress_thresholds(self, scope, evs, report):
        by_stage: dict[str, list[tuple[float, float]]] = defaultdict(list)  # (moisture, yield)
        for e in evs:
            stage = e.context.get("growth_stage") or e.context.get("stage")
            m = e.predicted.get("soil_moisture")
            y = e.outcome.get("actual_yield_frac")
            if stage and m is not None and y is not None:
                by_stage[stage].append((float(m), float(y)))
        for stage, pts in by_stage.items():
            if len(pts) < MIN_THRESHOLD:
                continue
            # threshold ≈ mean moisture among the runs that came out stressed
            stressed = [m for m, y in pts if y < 0.8]
            healthy = [m for m, y in pts if y >= 0.8]
            if len(stressed) < 5 or len(healthy) < 5:
                continue
            thr = round((statistics.fmean(stressed) + statistics.fmean(healthy)) / 2, 1)
            thr = max(30.0, min(80.0, thr))
            self.params.set(f"stress_threshold.{stage}", scope, thr, len(pts))
            report.add(f"stress_threshold.{stage}", scope, thr, len(pts))

    def _fit_ky(self, scope, evs, report):
        pairs = [(float(e.predicted["yield_frac"]), float(e.outcome["actual_yield_frac"]))
                 for e in evs
                 if e.predicted.get("yield_frac") is not None
                 and e.outcome.get("actual_yield_frac") is not None]
        if len(pairs) < MIN_KY:
            return
        # mean signed bias: predicted - actual. If we over-predict yield we are
        # under-penalising stress → raise Ky; and vice-versa.
        bias = statistics.fmean(p - a for p, a in pairs)
        base = float(self.params.resolve("ky_yield_response", [scope, "global"], 1.05))
        ky = round(max(0.5, min(1.8, base + 0.8 * bias)), 4)
        self.params.set("ky_yield_response", scope, ky, len(pairs))
        report.add("ky_yield_response", scope, ky, len(pairs))

    def _fit_weather_trust(self, scope, evs, report):
        errs = []
        for e in evs:
            pr = e.predicted.get("forecast_rain_mm")
            ar = e.outcome.get("actual_rain_mm")
            if pr is not None and ar is not None:
                errs.append(abs(float(pr) - float(ar)))
        if len(errs) < MIN_TRUST:
            return
        mae = statistics.fmean(errs)
        # map MAE (mm) → trust in [0.4, 0.95]: 0mm→0.95, 20mm→~0.5
        trust = round(max(0.4, min(0.95, 0.95 - mae / 40.0)), 4)
        self.params.set("source_trust.weather_api", scope, trust, len(errs))
        report.add("source_trust.weather_api", scope, trust, len(errs))
