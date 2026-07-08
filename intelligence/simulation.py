"""
intelligence/simulation.py — Phase 4: Simulation Engine (Digital Twin core).

Never recommend immediately: generate candidate futures per action via
Monte Carlo over uncertain weather + uncertain current state, propagate each
sample through the physics water balance for a 7-day horizon, and summarize
distributions (mean, P10, P90) — not point estimates.

stdlib `random` only; deterministic under an explicit seed for testability.
"""

from __future__ import annotations

import random
import statistics

from intelligence import physics
from intelligence.state import Action, Estimate, FarmState, SimulatedFuture

HORIZON_DAYS = 7
DEFAULT_SAMPLES = 300

# Economics (₹, representative — calibration from outcome_records on roadmap).
# profit_index is reported as PERCENT of potential farm value so the utility
# normalization (÷100) is unit-consistent across farm sizes.
WATER_COST_PER_KL_INR = 3.0
YIELD_VALUE_PER_ACRE_INR = 50_000.0   # gross value of 100% yield, per acre
TREATMENT_COST_PER_ACRE_INR = 2_000.0


def candidate_actions(state: FarmState, irrigation_saving_pct: float) -> list[Action]:
    """Generate the discrete action set for irrigation decisions."""
    stage = state.growth_stage
    target = {"early": 65.0, "mid": 70.0, "late": 55.0}[stage]
    moisture = state.soil_moisture.value if state.soil_moisture else 50.0
    deficit_mm, litres_full = physics.deficit_to_litres(
        moisture, target, state.crop, stage, state.soil_type,
        state.land_acres, irrigation_saving_pct)
    return [
        Action(key="no_irrigation", label="Do not irrigate", water_litres=0),
        Action(key="irrigate_today", label="Irrigate today (full deficit)",
               water_litres=litres_full,
               cost_inr=litres_full / 1000.0 * WATER_COST_PER_KL_INR,
               params={"effective_mm": deficit_mm}),
        Action(key="irrigate_half", label="Irrigate today (half deficit)",
               water_litres=litres_full // 2,
               cost_inr=litres_full / 2000.0 * WATER_COST_PER_KL_INR,
               params={"effective_mm": deficit_mm / 2.0}),
        Action(key="wait_2_days", label="Wait 2 days, then irrigate if no rain",
               water_litres=litres_full,
               cost_inr=litres_full / 1000.0 * WATER_COST_PER_KL_INR,
               params={"delay_days": 2, "conditional_on_no_rain": True,
                       "effective_mm": deficit_mm}),
    ]


def _sample_estimate(rng: random.Random, est: Estimate | None,
                     default: float, lo: float, hi: float) -> float:
    if est is None:
        return default
    return max(lo, min(hi, rng.gauss(est.value, est.sigma)))


def simulate_action(state: FarmState, action: Action, *,
                    n_samples: int = DEFAULT_SAMPLES,
                    seed: int | None = None) -> SimulatedFuture:
    """Monte Carlo rollout of one action over HORIZON_DAYS."""
    rng = random.Random(seed)
    stage = state.growth_stage
    stress_threshold = {"early": 55.0, "mid": 60.0, "late": 45.0}[stage]
    # Effective (root-zone) water per application. deficit_to_litres already
    # grossed up for infiltration + method losses, so we apply the NET deficit
    # here — double-discounting was V20-rc bug #1 (irrigation barely raised
    # moisture, corrupting the ranking).
    irrigation_eff_mm_full = float(action.params.get("effective_mm", 0.0))

    yields, profits, disease_risks, water_used = [], [], [], []
    base_disease = sum(state.disease.probs.values())

    for _ in range(n_samples):
        moisture = _sample_estimate(rng, state.soil_moisture, 50.0, 0.0, 100.0)
        rain_prob = _sample_estimate(rng, state.rain_prob_pct, 20.0, 0.0, 100.0) / 100.0
        rain_mm_if = max(0.0, rng.gauss(
            state.forecast_rain_mm.value if state.forecast_rain_mm else 5.0,
            state.forecast_rain_mm.sigma if state.forecast_rain_mm else 4.0))
        tmean = _sample_estimate(rng, state.temp_c, 30.0, 5.0, 48.0)
        et0 = physics.et0_hargreaves(tmean + 5.0, tmean - 5.0, state.lat)

        stress_days = 0
        wet_days = 0
        applied_l = 0.0
        delay = int(action.params.get("delay_days", 0))
        conditional = bool(action.params.get("conditional_on_no_rain", False))
        irrigated = False

        for day in range(HORIZON_DAYS):
            rain_today = rain_mm_if if rng.random() < rain_prob else 0.0
            irr_eff_mm = 0.0
            if action.water_litres > 0 and not irrigated:
                due = day >= delay
                skip = conditional and rain_today > 2.0
                if due and not skip:
                    irr_eff_mm = irrigation_eff_mm_full
                    applied_l = float(action.water_litres)
                    irrigated = True
            moisture = physics.water_balance_step(
                moisture, state.crop, stage, state.soil_type, et0, rain_today,
                0.0, irrigation_effective_mm=irr_eff_mm)
            if moisture < stress_threshold:
                stress_days += 1
            if moisture > 85.0 or rain_today > 5.0:
                wet_days += 1

        # Yield response: each stress-day in the horizon costs ~2.5% yield.
        # Terminal continuation value (finite-horizon MDP correction): the
        # moisture level ENTERING the next week is future stress not yet
        # counted — without it, exhausting the soil on day 7 looked free
        # (V20-rc bug #3: no_irrigation dominated even in hot/dry regimes).
        terminal_stress = max(0.0, (stress_threshold - moisture) / stress_threshold)
        y = max(0.2, (state.expected_yield_frac.value if state.expected_yield_frac
                      else 0.9) - 0.025 * stress_days - 0.10 * terminal_stress)
        # Disease risk: prolonged wetness amplifies fungal pressure
        d_risk = min(0.95, base_disease * (1.0 + 0.12 * wet_days))
        farm_value = YIELD_VALUE_PER_ACRE_INR * max(state.land_acres, 0.1)
        profit_inr = (y * farm_value
                      - applied_l / 1000.0 * WATER_COST_PER_KL_INR
                      - d_risk * TREATMENT_COST_PER_ACRE_INR * max(state.land_acres, 0.1))
        profit = profit_inr / farm_value * 100.0  # % of potential farm value
        yields.append(y)
        disease_risks.append(d_risk)
        profits.append(profit)
        water_used.append(applied_l)

    yields.sort()
    n = len(yields)
    return SimulatedFuture(
        action=action,
        yield_frac_mean=round(statistics.fmean(yields), 4),
        yield_frac_p10=round(yields[max(0, int(0.10 * n) - 1)], 4),
        yield_frac_p90=round(yields[min(n - 1, int(0.90 * n))], 4),
        disease_risk=round(statistics.fmean(disease_risks), 4),
        water_used_l=round(statistics.fmean(water_used), 1),
        profit_index_mean=round(statistics.fmean(profits), 3),
        profit_index_sigma=round(statistics.pstdev(profits), 3),
        n_samples=n,
    )


def simulate_all(state: FarmState, actions: list[Action], *,
                 n_samples: int = DEFAULT_SAMPLES,
                 seed: int | None = 42) -> list[SimulatedFuture]:
    return [simulate_action(state, a, n_samples=n_samples,
                            seed=None if seed is None else seed + i)
            for i, a in enumerate(actions)]
