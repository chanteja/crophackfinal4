"""
intelligence/estimation.py — Phase 2: State Estimation Engine.

Observations are noisy; the farm is a hidden state. This engine converts
fused observations + physics into Estimates (value ± σ + confidence + evidence).

Method: physics-informed prior (water balance simulated over recent days)
combined with direct observations via inverse-variance fusion — a lightweight
scalar Kalman update: posterior precision = prior precision + obs precision.
"""

from __future__ import annotations

import logging
import math

from intelligence import observation as obs_layer
from intelligence import physics
from intelligence.state import DiseaseBelief, Estimate, FarmState

logger = logging.getLogger("cropdoctor.intelligence.estimation")

# Target moisture (% field capacity) below which stress accumulates, per stage
STRESS_THRESHOLD_PCT = {"early": 55.0, "mid": 60.0, "late": 45.0}

# Ambient disease pressure prior by humidity/temperature regime
HIGH_HUMIDITY_DISEASES = {"Late Blight": 0.10, "Blast": 0.08, "Early Blight": 0.06}


def _kalman_fuse(prior: Estimate, obs_value: float, obs_sigma: float,
                 obs_conf: float, evidence: str) -> Estimate:
    """Scalar Kalman/precision-weighted update of prior with one observation."""
    p_prior = 1.0 / max(prior.sigma, 1e-6) ** 2
    p_obs = 1.0 / max(obs_sigma, 1e-6) ** 2
    p_post = p_prior + p_obs
    value = (prior.value * p_prior + obs_value * p_obs) / p_post
    sigma = math.sqrt(1.0 / p_post)
    conf = min(0.99, 1.0 - (1.0 - prior.confidence) * (1.0 - obs_conf))
    return Estimate(value=value, sigma=sigma, confidence=conf,
                    evidence=prior.evidence + [evidence])


def estimate_soil_moisture(state: FarmState, recent_rain_mm: list[float],
                           tmax_c: float, tmin_c: float) -> Estimate:
    """
    Physics prior: simulate water balance from an assumed mid-range start over
    the rain history window; then fuse any direct moisture observations.
    """
    stage = state.growth_stage
    et0 = physics.et0_hargreaves(tmax_c, tmin_c, state.lat)
    moisture = 65.0  # assumed post-irrigation/mid-season starting point
    for rain in recent_rain_mm[-7:]:
        moisture = physics.water_balance_step(
            moisture, state.crop, stage, state.soil_type, et0, rain, 0.0)
    # Prior sigma grows with simulation length & lack of anchoring
    prior = Estimate(value=moisture, sigma=12.0, confidence=0.55,
                     evidence=[f"physics:water_balance(et0={et0:.1f}mm/d,"
                               f"rain7d={sum(recent_rain_mm[-7:]):.0f}mm)"])
    direct = [o for o in state.observations if o.feature == "soil_moisture_pct"]
    fused = obs_layer.fuse(direct)
    if fused:
        v, s, c = fused
        prior = _kalman_fuse(prior, v, s, c, f"observed:soil_moisture({len(direct)} obs)")
    return prior


def estimate_crop_stress(state: FarmState, moisture: Estimate,
                         thresholds: dict | None = None) -> Estimate:
    """Stress index 0..1 from moisture deficit relative to stage threshold.

    ``thresholds`` overrides the static per-stage thresholds with LEARNED ones
    (agrilearn param store) when provided — same math, sharper numbers.
    """
    threshold = (thresholds or STRESS_THRESHOLD_PCT)[state.growth_stage]
    deficit = max(0.0, threshold - moisture.value)
    stress = min(1.0, deficit / max(threshold, 1.0) * 1.8)
    # σ propagates: d(stress)/d(moisture) ≈ 1.8/threshold
    sigma = min(0.5, moisture.sigma * 1.8 / threshold)
    return Estimate(value=round(stress, 3), sigma=round(sigma, 3),
                    confidence=moisture.confidence,
                    evidence=[f"moisture={moisture.value:.0f}%±{moisture.sigma:.0f} "
                              f"vs threshold={threshold:.0f}% ({state.growth_stage})"])


def estimate_yield_frac(stress: Estimate, disease: DiseaseBelief,
                        ky: float | None = None) -> Estimate:
    """
    Expected yield as fraction of potential. FAO-33 style linear response:
    yield_loss ≈ Ky × stress; disease adds expected loss ≈ Σ p_d × loss_d.
    """
    ky = 1.05 if ky is None else float(ky)  # aggregate yield response factor
    water_loss = min(0.6, ky * stress.value * 0.5)
    disease_loss = min(0.5, sum(p * 0.35 for p in disease.probs.values()))
    yfrac = max(0.2, 1.0 - water_loss - disease_loss)
    sigma = min(0.30, stress.sigma * 0.5 + 0.05 + 0.10 * disease.unknown_mass)
    conf = stress.confidence * (1.0 - 0.3 * disease.unknown_mass)
    return Estimate(value=round(yfrac, 3), sigma=round(sigma, 3),
                    confidence=round(conf, 3),
                    evidence=[f"water_loss={water_loss:.2f}",
                              f"disease_loss={disease_loss:.2f}"])


def ambient_disease_prior(humidity_pct: float, temp_c: float,
                          regional_events: int = 0,
                          base: dict | None = None) -> DiseaseBelief:
    """
    Prior disease pressure from weather regime + regional heatmap signal.
    regional_events: recent detections of any disease in the district (heatmap).
    """
    belief = DiseaseBelief(evidence=[f"humidity={humidity_pct:.0f}%",
                                     f"temp={temp_c:.0f}C",
                                     f"regional_events={regional_events}"])
    hh = base or HIGH_HUMIDITY_DISEASES
    if humidity_pct >= 75.0 and 18.0 <= temp_c <= 32.0:
        belief.probs = dict(hh)
    elif humidity_pct >= 60.0:
        belief.probs = {k: v * 0.5 for k, v in hh.items()}
    # Regional outbreak signal raises all priors (bounded)
    if regional_events > 0:
        boost = min(2.0, 1.0 + 0.15 * regional_events)
        belief.probs = {k: min(0.35, v * boost) for k, v in belief.probs.items()}
    return belief


def estimate(state: FarmState, *, tmax_c: float, tmin_c: float,
             humidity_pct: float, recent_rain_mm: list[float],
             rain_prob_pct: float, forecast_rain_mm: float,
             regional_events: int = 0,
             stress_thresholds: dict | None = None,
             ky: float | None = None,
             disease_prior: dict | None = None) -> FarmState:
    """Populate all hidden-state estimates on the FarmState in place."""
    state.temp_c = Estimate(value=(tmax_c + tmin_c) / 2, sigma=1.5, confidence=0.9,
                            evidence=["weather"])
    state.rain_prob_pct = Estimate(value=rain_prob_pct, sigma=10.0, confidence=0.8,
                                   evidence=["forecast"])
    state.forecast_rain_mm = Estimate(value=forecast_rain_mm,
                                      sigma=max(2.0, forecast_rain_mm * 0.5),
                                      confidence=0.7, evidence=["forecast"])
    state.soil_moisture = estimate_soil_moisture(state, recent_rain_mm, tmax_c, tmin_c)
    taw = physics.AWC_MM_PER_M.get(state.soil_type, 170.0) * \
        physics.ROOT_DEPTH_M.get(state.growth_stage, 0.5)
    threshold = (stress_thresholds or STRESS_THRESHOLD_PCT)[state.growth_stage]
    deficit_mm = max(0.0, (threshold - state.soil_moisture.value) / 100.0 * taw)
    state.water_deficit = Estimate(
        value=round(deficit_mm, 1),
        sigma=round(state.soil_moisture.sigma / 100.0 * taw, 1),
        confidence=state.soil_moisture.confidence,
        evidence=[f"TAW={taw:.0f}mm, target={threshold:.0f}%"])
    state.crop_stress = estimate_crop_stress(state, state.soil_moisture, stress_thresholds)
    if not state.disease.probs:
        state.disease = ambient_disease_prior(humidity_pct, (tmax_c + tmin_c) / 2,
                                              regional_events, base=disease_prior)
    state.expected_yield_frac = estimate_yield_frac(state.crop_stress, state.disease, ky)
    return state
