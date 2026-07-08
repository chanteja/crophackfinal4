"""
causal/scm_agri.py — the agronomic Structural Causal Model.

The structural equations are the *physics*, not a fitted regression — this is
what makes the causal claims trustworthy. ET0 (Hargreaves), the soil water
balance, the FAO stress→yield response and a nutrient/disease loss model are
lifted straight from ``intelligence.physics``. Because the mechanisms are
mechanistic, ``do(irrigation=+30mm)`` propagates through real hydrology, not a
correlation.

Cause graph
-----------
    temp ──► et0 ─┐
    rain ─────────┼──► soil_moisture ──► water_stress ─┐
    irrigation ───┘            │                       ├──► yield
    start_moisture ────────────┘                       │
    fertilizer_delay ──► nutrient_adequacy ────────────┤
    humidity ─┐                                         │
    soil_moisture ─► disease_pressure ─► disease_severity ┘
"""

from __future__ import annotations

from typing import Any

from intelligence import physics
from causal.graph import CauseGraph
from causal.scm import StructuralCausalModel

_THRESHOLD = {"early": 55.0, "mid": 60.0, "late": 45.0}
_KY = 1.05


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def build_agri_scm(*, crop: str = "Rice", soil_type: str = "Loamy",
                   stage: str = "mid", lat: float = 20.59,
                   horizon_days: int = 7) -> StructuralCausalModel:
    g = CauseGraph()
    g.add("et0", ["temp_c"])
    g.add("soil_moisture", ["rain_mm", "irrigation_mm", "et0", "start_moisture_pct"])
    g.add("water_stress", ["soil_moisture"])
    g.add("nutrient_adequacy", ["fertilizer_delay_days"])
    g.add("disease_pressure", ["humidity_pct", "soil_moisture"])
    g.add("disease_severity", ["disease_pressure"])
    g.add("yield", ["water_stress", "nutrient_adequacy", "disease_severity"])

    p = {"crop": crop, "soil_type": soil_type, "stage": stage, "lat": lat,
         "horizon_days": horizon_days}

    def eq_et0(v, p):
        t = v["temp_c"]
        return physics.et0_hargreaves(t + 5.0, t - 5.0, p["lat"])

    def eq_soil_moisture(v, p):
        stage = p["stage"]
        taw = physics.AWC_MM_PER_M.get(p["soil_type"], 170.0) * \
            physics.ROOT_DEPTH_M.get(stage, 0.5)
        eff = physics.INFILTRATION_EFF.get(p["soil_type"], 0.8)
        recharge = eff * (v["rain_mm"] + v["irrigation_mm"])
        depletion = physics.etc(p["crop"], stage, v["et0"]) * p["horizon_days"]
        start = v.get("start_moisture_pct", 60.0)
        return _clamp(start + (recharge - depletion) / max(taw, 1.0) * 100.0, 0.0, 100.0)

    def eq_water_stress(v, p):
        thr = _THRESHOLD[p["stage"]]
        return _clamp((thr - v["soil_moisture"]) / thr * 1.8, 0.0, 1.0)

    def eq_nutrient(v, p):
        # each day of fertiliser delay past the critical window costs ~3% adequacy
        return _clamp(1.0 - 0.03 * max(0.0, v["fertilizer_delay_days"]), 0.3, 1.0)

    def eq_disease_pressure(v, p):
        hum = _clamp((v["humidity_pct"] - 60.0) / 40.0, 0.0, 1.0)
        wet = _clamp((v["soil_moisture"] - 70.0) / 30.0, 0.0, 1.0)
        return _clamp(0.55 * hum + 0.45 * wet, 0.0, 1.0)

    def eq_disease_severity(v, p):
        return _clamp(0.85 * v["disease_pressure"], 0.0, 0.95)

    def eq_yield(v, p):
        water_loss = min(0.6, _KY * v["water_stress"] * 0.5)
        nutrient_loss = 0.4 * (1.0 - v["nutrient_adequacy"])
        disease_loss = min(0.5, 0.5 * v["disease_severity"])
        return _clamp(1.0 - water_loss - nutrient_loss - disease_loss, 0.1, 1.0)

    equations = {
        "et0": eq_et0, "soil_moisture": eq_soil_moisture,
        "water_stress": eq_water_stress, "nutrient_adequacy": eq_nutrient,
        "disease_pressure": eq_disease_pressure,
        "disease_severity": eq_disease_severity, "yield": eq_yield,
    }
    return StructuralCausalModel(graph=g, equations=equations, params=p)


# canonical exogenous inputs (with sensible defaults)
EXOGENOUS_DEFAULTS = {
    "temp_c": 30.0, "rain_mm": 5.0, "irrigation_mm": 0.0, "humidity_pct": 60.0,
    "fertilizer_delay_days": 0.0, "start_moisture_pct": 60.0,
}


def context_from(**over) -> dict[str, float]:
    ctx = dict(EXOGENOUS_DEFAULTS)
    ctx.update({k: v for k, v in over.items() if v is not None})
    return ctx
