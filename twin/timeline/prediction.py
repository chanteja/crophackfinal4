"""
twin/timeline/prediction.py — the prediction timeline.

From the current synchronised state, roll the physics + disease models forward
day-by-day to produce a *trajectory*: predicted soil moisture, crop stress,
yield, and disease severity for each of the next N days, with uncertainty that
widens with the horizon (weather becomes climatology, errors compound). Because
it starts from the live state, the timeline silently refreshes every time an
event moves the present — the "living forecast" the batch twin could never give.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from intelligence import physics
from twin.sync.disease_model import advance_disease

_TARGET = {"early": 65.0, "mid": 70.0, "late": 55.0}
_THRESHOLD = {"early": 55.0, "mid": 60.0, "late": 45.0}
_KY = 1.05
_DAY = 86400.0


@dataclass
class TimelinePoint:
    day: int
    t: float
    soil_moisture_pct: float
    crop_stress: float
    expected_yield_frac: float
    disease_severity: float
    sigma: float
    def as_dict(self) -> dict[str, Any]:
        return self.__dict__


class PredictionTimeline:
    def project(self, state, *, horizon_days: int = 7,
                assume_irrigation: bool = False) -> list[TimelinePoint]:
        stage = state.growth_stage
        soil = state.get("soil_moisture_pct", 55.0)
        temp = state.get("temp_c", 30.0)
        rain_prob = (state.get("rain_prob_pct", 20.0) or 20.0) / 100.0
        rain_mm = state.get("forecast_rain_mm", 4.0) or 4.0
        humidity = state.get("humidity_pct", 65.0)
        severity = state.get("disease_severity", 0.0) or 0.0
        et0 = physics.et0_hargreaves(temp + 5.0, temp - 5.0, state.lat)
        base_yield = state.get("expected_yield_frac", 0.9) or 0.9

        points: list[TimelinePoint] = []
        t0 = state.as_of
        stress_days = 0
        for day in range(1, horizon_days + 1):
            expected_rain = rain_prob * rain_mm            # expectation, not a draw
            irr_mm = 0.0
            thr = _THRESHOLD[stage]
            if assume_irrigation and soil < thr:
                irr_mm = max(0.0, (_TARGET[stage] - soil) / 100.0 *
                             physics.AWC_MM_PER_M.get(state.soil_type, 170.0) *
                             physics.ROOT_DEPTH_M.get(stage, 0.5))
            soil = physics.water_balance_step(soil, state.crop, stage,
                                              state.soil_type, et0, expected_rain,
                                              irrigation_mm=0.0,
                                              irrigation_effective_mm=irr_mm)
            stress = min(1.0, max(0.0, (thr - soil) / thr * 1.8))
            if soil < thr:
                stress_days += 1
            severity = advance_disease(severity if severity > 0 else 0.0,
                                       from_t=t0 + (day - 1) * _DAY,
                                       to_t=t0 + day * _DAY, humidity_pct=humidity,
                                       temp_c=temp, rain_prob_pct=rain_prob * 100)
            disease_loss = min(0.6, 0.4 * severity)
            yfrac = max(0.2, base_yield - 0.025 * stress_days - disease_loss)
            sigma = round(0.03 * (day ** 0.5), 4)          # uncertainty grows w/ horizon
            points.append(TimelinePoint(
                day=day, t=t0 + day * _DAY, soil_moisture_pct=round(soil, 2),
                crop_stress=round(stress, 4), expected_yield_frac=round(yfrac, 4),
                disease_severity=round(severity, 4), sigma=sigma))
        return points
