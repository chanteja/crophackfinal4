"""
intelligence/pipeline.py — Decision Orchestrator.

The full architecture, end to end:

    Observations → State Estimation → Uncertainty → Simulation →
    Optimization → Decision → Explanation → Governance → (Outcome Tracking)

Reuses existing services (no rewrites):
  - AdvisoryService.get_weather_forecast  → weather with its own
    cache→API→climatology fallback (wrapped again in run_engine so the
    orchestrator sees fallback usage explicitly)
  - IRRIGATION_SAVING / CROP_DATA          → agronomic constants
  - heatmap_service (optional)             → regional disease pressure prior
  - onnx_engine DetectionResult (optional) → Bayesian vision update

Every engine call is wrapped by reliability.run_engine — the orchestrator
never assumes success and every Decision carries engine health.
"""

from __future__ import annotations

import logging
from typing import Optional

from intelligence import bayes, decision as decision_engine, estimation
from intelligence import explanation, governance, simulation
from intelligence.observation import validate
from intelligence.reliability import FallbackStep, run_engine
from intelligence.state import Decision, FarmState, Source

logger = logging.getLogger("cropdoctor.intelligence.pipeline")


async def _weather_primary(lat: float, lng: float) -> dict:
    from backend.app.services.advisory_service import AdvisoryService
    return await AdvisoryService().get_weather_forecast(lat, lng)


def _weather_climatology(lat: float, lng: float) -> dict:
    from backend.app.services.advisory_service import AdvisoryService
    return AdvisoryService()._fallback_weather(lat)


async def _regional_events(district: str) -> int:
    """Recent disease detections in district (heatmap signal). Best-effort."""
    try:
        from backend.app.core.database import AsyncSessionLocal
        from sqlalchemy import text
        async with AsyncSessionLocal() as db:
            row = (await db.execute(text(
                "SELECT COUNT(*) FROM disease_detections dd "
                "JOIN farmers f ON dd.farmer_id = f.id "
                "WHERE f.district = :d AND dd.detected_at > NOW() - INTERVAL '14 days'"
            ), {"d": district})).scalar()
            return int(row or 0)
    except Exception:
        return 0


async def decide_irrigation(state: FarmState, *,
                            vision_top_k: Optional[dict[str, float]] = None,
                            image_quality: float = 1.0,
                            max_water_litres: float = float("inf"),
                            n_samples: int = 300,
                            seed: int | None = 42,
                            platform=None) -> Decision:
    """
    Produce a governed, explained irrigation Decision for the given FarmState.
    vision_top_k: optional {disease: prob} from onnx_engine top_3 for Bayesian
    disease update.
    """
    from backend.app.services.advisory_service import IRRIGATION_SAVING

    # ── Learned intelligence: resolve scoped learned params (agrilearn). ──
    # Falls back to V20 static constants when the platform is absent or cold.
    _stress_thr = _ky = _dprior = _cal_knots = None
    _uweights = decision_engine.UtilityWeights()
    if platform is not None:
        lc = platform.constants
        ck, dk = state.crop, state.district
        _stress_thr = {stg: lc.stress_threshold(stg, crop=ck, district=dk)
                       for stg in ('early', 'mid', 'late')}
        _ky = lc.ky_yield_response(crop=ck, district=dk)
        _dprior = lc.disease_prior(crop=ck, district=dk)
        _cal_knots = lc.disease_calibration_knots(crop=ck, district=dk)
        try:
            _uweights = decision_engine.UtilityWeights(**lc.utility_weights(crop=ck, district=dk))
        except TypeError:
            _uweights = decision_engine.UtilityWeights()

    engine_health = []

    # ── 1. Weather (reliability-wrapped with explicit fallback chain) ────────
    wx_out = await run_engine(
        "weather",
        [FallbackStep("owm_api_or_cache", _weather_primary, confidence=0.95),
         FallbackStep("climatology", _weather_climatology, confidence=0.55)],
        state.lat, state.lng, retries=1, timeout_s=10.0)
    engine_health.append(wx_out)
    daily = (wx_out.result or {"daily": []}).get("daily", [])
    if not daily:
        daily = _weather_climatology(state.lat, state.lng)["daily"]
    today = daily[0]

    # ── 2. Observation layer: validate raw weather into Observations ─────────
    src = Source.WEATHER_API if wx_out.fallback_used is None else Source.CLIMATOLOGY
    for feat, val in [("temp_c", today.get("temp_day", 30.0)),
                      ("rain_prob_pct", today.get("rain_prob", 10.0))]:
        ob = validate(src, feat, float(val))
        if ob:
            state.observations.append(ob)

    # ── 3. Regional disease pressure (best-effort, non-blocking) ─────────────
    heat_out = await run_engine(
        "heatmap", [FallbackStep("district_events", _regional_events, confidence=0.75),
                    FallbackStep("zero_prior", lambda d: 0, confidence=0.30)],
        state.district, retries=0, timeout_s=3.0)
    engine_health.append(heat_out)
    regional_events = int(heat_out.result or 0)

    # ── 4. State estimation ───────────────────────────────────────────────────
    tmax = float(today.get("temp_max", today.get("temp_day", 30.0) + 4))
    tmin = float(today.get("temp_min", today.get("temp_day", 30.0) - 8))
    humidity = float(today.get("humidity", 65.0))
    rain_prob = float(today.get("rain_prob", 10.0))
    # Expected rain mm heuristic from prob (OWM 2.5 free tier lacks volume)
    forecast_rain_mm = rain_prob / 100.0 * 12.0
    recent_rain = [float(d.get("rain_prob", 10)) / 100.0 * 8.0 for d in daily[:3]]

    estimation.estimate(state, tmax_c=tmax, tmin_c=tmin, humidity_pct=humidity,
                        recent_rain_mm=recent_rain, rain_prob_pct=rain_prob,
                        forecast_rain_mm=forecast_rain_mm,
                        regional_events=regional_events,
                        stress_thresholds=_stress_thr, ky=_ky,
                        disease_prior=_dprior)

    # ── 5. Bayesian vision update (if an image was analyzed) ─────────────────
    if vision_top_k:
        state.disease = bayes.update_with_vision(
            state.disease, vision_top_k, channel="vision_onnx",
            image_quality=image_quality)

    # Learned probability calibration (isotonic) on the disease posterior.
    if _cal_knots:
        from intelligence.learning import calibrate as _calibrate
        state.disease.probs = {k: _calibrate(v, _cal_knots)
                               for k, v in state.disease.probs.items()}
    # V22: online (per-outcome) calibration on top of the batch isotonic map.
    if platform is not None and getattr(platform, "continual", None) is not None \
            and platform.continual.calibrator.n > 0 and state.disease.probs:
        state.disease.probs = {k: platform.calibrate_online(v)
                               for k, v in state.disease.probs.items()}

    # ── 6. Simulation of candidate futures ───────────────────────────────────
    saving = IRRIGATION_SAVING.get(state.irrigation_method, 0)
    actions = simulation.candidate_actions(state, saving)
    futures = simulation.simulate_all(state, actions, n_samples=n_samples, seed=seed)

    # ── 7. Optimization + decision selection ─────────────────────────────────
    weights = _uweights
    constraints = decision_engine.Constraints(max_water_litres=max_water_litres)
    ranking = decision_engine.rank(futures, constraints=constraints, weights=weights,
                                   land_acres=state.land_acres)

    confs = [e.confidence for e in [state.soil_moisture, state.crop_stress,
                                    state.expected_yield_frac] if e]
    state_conf = sum(confs) / len(confs) if confs else 0.0
    conf = decision_engine.decision_confidence(ranking, state_conf)

    d = Decision(confidence=conf, tier=decision_engine.tier(conf),
                 ranking=ranking, engine_health=engine_health)
    chosen = None
    feasible = [r for r in ranking if r.get("feasible")]
    if feasible:
        chosen_key = feasible[0]["action"]
        chosen = next(f for f in futures if f.action.key == chosen_key)
        d.action = chosen.action
        d.utility = feasible[0]["utility"]

    # ── 8. Explanation ────────────────────────────────────────────────────────
    d.explanation = explanation.build(state, d, chosen, futures, weights)

    # ── 9. Governance gates (may abstain / downgrade tier) ───────────────────
    d = governance.apply(state, d)

    # ── Learning flywheel: suggest → safe adopt → commit as training data ──
    if platform is not None:
        rec = platform.recommender.suggest(state, d)
        learning_meta = {"model_action": rec.model_action,
                         "final_action": rec.final_action,
                         "mode": rec.mode, "adopted": False,
                         "provenance": rec.provenance}
        if rec.changed and d.action is not None:
            cand = next((f for f in futures if f.action.key == rec.final_action), None)
            if cand is not None:
                prev_action, prev_util = d.action, d.utility
                d.action, d.utility = cand.action, next(
                    (r["utility"] for r in d.ranking
                     if r["action"] == cand.action.key), d.utility)
                safe = (governance.gate_safety(state, d).passed and
                        governance.gate_contradiction(state, d).passed)
                if safe:
                    learning_meta["adopted"] = True
                    if rec.mode == "explore" and d.tier == "auto":
                        d.tier = "review"  # surface exploratory picks for a human
                else:
                    d.action, d.utility = prev_action, prev_util  # revert unsafe
        d.explanation = dict(d.explanation, learning=learning_meta)
        platform.recommender.commit(state, d, provenance=rec.provenance)

    logger.info("decision=%s tier=%s conf=%.2f action=%s",
                d.decision_id, d.tier, d.confidence,
                d.action.key if d.action else "abstain")
    return d
