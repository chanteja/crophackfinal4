"""
tests/test_v20_intelligence.py — V20 Decision Intelligence test suite.

Pure-logic tests: no DB, no network. Run: pytest tests/test_v20_intelligence.py -q
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence import bayes, decision, estimation, governance, learning
from intelligence import observation, physics, simulation
from intelligence.reliability import FallbackStep, run_engine
from intelligence.state import (Action, Decision, DiseaseBelief, EngineOutput,
                                EngineStatus, Estimate, FarmState, Source)


# ── Observation layer ────────────────────────────────────────────────────────

def test_observation_rejects_impossible_values():
    assert observation.validate(Source.SENSOR, "temp_c", 120.0) is None
    assert observation.validate(Source.SENSOR, "soil_moisture_pct", -5.0) is None
    assert observation.validate(Source.SENSOR, "temp_c", float("nan")) is None


def test_observation_anomaly_downweights_quality():
    import time
    prev = observation.validate(Source.SENSOR, "soil_moisture_pct", 48.0,
                                timestamp=time.time() - 3600)
    curr = observation.validate(Source.SENSOR, "soil_moisture_pct", 5.0,
                                previous=prev)
    assert curr is not None
    assert curr.quality < prev.quality * 0.5
    assert curr.meta.get("anomaly") == "rate_of_change"


def test_fusion_reduces_sigma_and_weights_quality():
    a = observation.validate(Source.SENSOR, "temp_c", 30.0)
    b = observation.validate(Source.CLIMATOLOGY, "temp_c", 36.0)
    v, sigma, conf = observation.fuse([a, b])
    assert 30.0 < v < 36.0
    assert abs(v - 30.0) < abs(v - 36.0)  # pulled toward higher-quality sensor
    assert sigma < min(a.uncertainty, b.uncertainty)
    assert 0 < conf <= 0.99


# ── Physics ──────────────────────────────────────────────────────────────────

def test_et0_positive_and_seasonal():
    summer = physics.et0_hargreaves(40, 26, lat_deg=17.0, day_of_year=150)
    winter = physics.et0_hargreaves(24, 10, lat_deg=17.0, day_of_year=10)
    assert summer > winter > 0
    assert 2.0 < summer < 12.0  # plausible mm/day for India


def test_water_balance_conserves_bounds():
    m = 50.0
    for _ in range(10):
        m = physics.water_balance_step(m, "Rice", "mid", "Loamy", 6.0, 0.0, 0.0)
    assert 0.0 <= m < 50.0  # depletes without rain, never negative
    m2 = physics.water_balance_step(20.0, "Rice", "mid", "Loamy", 6.0, 200.0, 0.0)
    assert m2 == 100.0  # capped at field capacity


def test_deficit_to_litres_scales_with_area():
    _, l1 = physics.deficit_to_litres(40, 70, "Rice", "mid", "Loamy", 1.0)
    _, l2 = physics.deficit_to_litres(40, 70, "Rice", "mid", "Loamy", 2.0)
    assert l2 == pytest.approx(2 * l1, rel=0.01)
    _, l_drip = physics.deficit_to_litres(40, 70, "Rice", "mid", "Loamy", 1.0, 40.0)
    assert l_drip < l1  # drip saving reduces volume


# ── Estimation ───────────────────────────────────────────────────────────────

def _make_state(**kw) -> FarmState:
    defaults = dict(crop="Rice", soil_type="Loamy", irrigation_method="Flood",
                    land_acres=2.0, days_since_planting=45, lat=16.3, lng=80.4,
                    district="Guntur")
    defaults.update(kw)
    return FarmState(**defaults)


def test_estimation_populates_all_estimates_with_uncertainty():
    s = _make_state()
    estimation.estimate(s, tmax_c=36, tmin_c=24, humidity_pct=70,
                        recent_rain_mm=[0, 0, 2], rain_prob_pct=20,
                        forecast_rain_mm=3.0)
    for e in (s.soil_moisture, s.water_deficit, s.crop_stress,
              s.expected_yield_frac):
        assert e is not None and e.sigma > 0 and 0 < e.confidence <= 0.99
        assert e.evidence, "every estimate must carry evidence"
    assert 0 <= s.crop_stress.value <= 1


def test_dry_spell_increases_stress():
    dry, wet = _make_state(), _make_state()
    estimation.estimate(dry, tmax_c=42, tmin_c=28, humidity_pct=40,
                        recent_rain_mm=[0] * 7, rain_prob_pct=5, forecast_rain_mm=0)
    estimation.estimate(wet, tmax_c=30, tmin_c=22, humidity_pct=80,
                        recent_rain_mm=[15] * 7, rain_prob_pct=80, forecast_rain_mm=20)
    assert dry.crop_stress.value > wet.crop_stress.value
    assert dry.expected_yield_frac.value < wet.expected_yield_frac.value


def test_direct_moisture_observation_tightens_estimate():
    s1, s2 = _make_state(), _make_state()
    ob = observation.validate(Source.SENSOR, "soil_moisture_pct", 35.0)
    s2.observations.append(ob)
    kwargs = dict(tmax_c=36, tmin_c=24, humidity_pct=60,
                  recent_rain_mm=[0, 0, 0], rain_prob_pct=10, forecast_rain_mm=1)
    estimation.estimate(s1, **kwargs)
    estimation.estimate(s2, **kwargs)
    assert s2.soil_moisture.sigma < s1.soil_moisture.sigma  # Kalman fusion
    assert s2.soil_moisture.confidence > s1.soil_moisture.confidence


# ── Bayesian updating ────────────────────────────────────────────────────────

def test_bayes_vision_update_shifts_belief_not_replaces():
    prior = DiseaseBelief(probs={"Blast": 0.10, "Early Blight": 0.05})
    post = bayes.update_with_vision(prior, {"Blast": 0.85, "Brown Spot": 0.10})
    assert post.top[0] == "Blast"
    assert post.probs["Blast"] > prior.probs["Blast"]
    assert "Early Blight" in post.probs  # prior hypotheses retained
    assert post.unknown_mass >= bayes.UNKNOWN_FLOOR - 1e-9


def test_blurry_image_moves_belief_less():
    prior = DiseaseBelief(probs={"Blast": 0.10})
    sharp = bayes.update_with_vision(prior, {"Blast": 0.9}, image_quality=1.0)
    blurry = bayes.update_with_vision(prior, {"Blast": 0.9}, image_quality=0.2)
    assert sharp.probs["Blast"] > blurry.probs["Blast"]


def test_bayes_confidence_penalizes_close_posteriors():
    decisive = DiseaseBelief(probs={"Blast": 0.80, "Brown Spot": 0.10})
    ambiguous = DiseaseBelief(probs={"Blast": 0.41, "Brown Spot": 0.39})
    assert bayes.confidence(decisive) > bayes.confidence(ambiguous)


# ── Simulation ───────────────────────────────────────────────────────────────

def _estimated_state(moisture=30.0, rain_prob=10.0) -> FarmState:
    s = _make_state()
    s.soil_moisture = Estimate(moisture, 8.0, 0.7)
    s.crop_stress = Estimate(0.5, 0.1, 0.7)
    s.expected_yield_frac = Estimate(0.85, 0.1, 0.7)
    s.temp_c = Estimate(32.0, 1.5, 0.9)
    s.rain_prob_pct = Estimate(rain_prob, 10.0, 0.8)
    s.forecast_rain_mm = Estimate(rain_prob / 100 * 12, 4.0, 0.7)
    s.disease = DiseaseBelief(probs={"Blast": 0.08})
    return s


def test_simulation_deterministic_under_seed():
    s = _estimated_state()
    a = simulation.candidate_actions(s, 0)[1]
    f1 = simulation.simulate_action(s, a, n_samples=200, seed=7)
    f2 = simulation.simulate_action(s, a, n_samples=200, seed=7)
    assert f1 == f2


def test_irrigation_beats_nothing_when_dry():
    s = _estimated_state(moisture=25.0, rain_prob=5.0)
    actions = simulation.candidate_actions(s, 0)
    futures = simulation.simulate_all(s, actions, n_samples=300)
    by_key = {f.action.key: f for f in futures}
    assert by_key["irrigate_today"].yield_frac_mean > by_key["no_irrigation"].yield_frac_mean
    assert by_key["irrigate_today"].water_used_l > 0
    assert by_key["no_irrigation"].water_used_l == 0


def test_percentiles_ordered():
    s = _estimated_state()
    f = simulation.simulate_action(s, simulation.candidate_actions(s, 0)[0],
                                   n_samples=300, seed=1)
    assert f.yield_frac_p10 <= f.yield_frac_p90
    assert 0.0 <= f.yield_frac_p10 and f.yield_frac_p90 <= 1.2


# ── Optimization + decision ──────────────────────────────────────────────────

def test_pareto_front_removes_dominated():
    def fut(key, y, p, r, w):
        from intelligence.state import SimulatedFuture
        return SimulatedFuture(Action(key, key), y, y - 0.05, y + 0.05, r, w, p, 5.0, 100)
    good = fut("good", 0.9, 80, 0.1, 1000)
    dominated = fut("bad", 0.8, 70, 0.2, 2000)
    front = decision.pareto_front([good, dominated])
    assert front == [good]


def test_constraint_filter_marks_infeasible():
    s = _estimated_state(moisture=25.0)
    futures = simulation.simulate_all(s, simulation.candidate_actions(s, 0),
                                      n_samples=100)
    ranking = decision.rank(futures,
                            constraints=decision.Constraints(max_water_litres=1.0))
    feasible = [r for r in ranking if r["feasible"]]
    assert all(r["water_litres"] <= 1.0 for r in feasible)
    assert any(not r["feasible"] for r in ranking)


def test_tiering_thresholds():
    assert decision.tier(0.9) == "auto"
    assert decision.tier(0.6) == "review"
    assert decision.tier(0.2) == "abstain"


# ── Governance ───────────────────────────────────────────────────────────────

def test_governance_blocks_irrigation_before_harvest():
    s = _estimated_state()
    s.days_since_planting = 118  # Rice duration 120 → within final week
    d = Decision(action=Action("irrigate_today", "Irrigate", water_litres=5000),
                 confidence=0.9, tier="auto",
                 explanation={"factors": [1], "evidence": [1]})
    d = governance.apply(s, d)
    # No alternative in ranking → hard abstain
    assert d.tier == "abstain" and d.action is None
    gates = {g["gate"]: g["passed"] for g in d.governance["gates"]}
    assert gates["safety_rules"] is False


def test_governance_veto_reselects_zero_water_alternative():
    s = _estimated_state()
    s.days_since_planting = 118  # harvest window → irrigation vetoed
    d = Decision(action=Action("irrigate_today", "Irrigate", water_litres=5000),
                 confidence=0.9, tier="auto",
                 ranking=[{"action": "irrigate_today", "label": "Irrigate",
                           "feasible": True, "water_litres": 5000, "utility": 0.5},
                          {"action": "no_irrigation", "label": "Do not irrigate",
                           "feasible": True, "water_litres": 0, "utility": 0.45}],
                 explanation={"factors": [1], "evidence": [1]})
    d = governance.apply(s, d)
    assert d.action is not None and d.action.key == "no_irrigation"
    assert d.tier == "review"
    assert "governance_override" in d.explanation


def test_governance_contradiction_saturated_soil():
    s = _estimated_state(moisture=95.0)
    d = Decision(action=Action("irrigate_today", "Irrigate", water_litres=5000),
                 confidence=0.9, tier="auto",
                 explanation={"factors": [1], "evidence": [1]})
    d = governance.apply(s, d)
    assert d.tier == "abstain"


def test_governance_low_confidence_abstains_with_message():
    s = _estimated_state()
    d = Decision(action=Action("no_irrigation", "None"), confidence=0.1,
                 tier="abstain", explanation={"factors": [1], "evidence": [1]})
    d = governance.apply(s, d)
    assert d.action is None
    assert "agronomist" in d.explanation["abstention"].lower()


def test_governance_degraded_engine_caps_tier():
    s = _estimated_state()
    d = Decision(action=Action("no_irrigation", "None"), confidence=0.9,
                 tier="auto", explanation={"factors": [1], "evidence": [1]},
                 engine_health=[EngineOutput("weather", EngineStatus.DEGRADED)])
    d = governance.apply(s, d)
    assert d.tier == "review"


# ── Reliability ──────────────────────────────────────────────────────────────

def test_run_engine_falls_back_and_discounts_confidence():
    async def boom():
        raise RuntimeError("api down")

    def cached():
        return {"daily": []}

    out = asyncio.run(run_engine(
        "wx_test", [FallbackStep("api", boom, 0.95),
                    FallbackStep("cache", cached, 0.80)], retries=1))
    assert out.status == EngineStatus.DEGRADED
    assert out.fallback_used == "cache"
    assert out.confidence < 0.80
    assert out.ok


def test_run_engine_total_failure_envelope():
    async def boom():
        raise ValueError("nope")
    out = asyncio.run(run_engine("dead", [FallbackStep("only", boom)], retries=0))
    assert out.status == EngineStatus.FAILED and not out.ok
    assert out.confidence == 0.0 and "nope" in out.error


# ── Learning / evaluation ────────────────────────────────────────────────────

def test_brier_and_yield_error():
    assert learning.brier(0.9, True) == pytest.approx(0.01)
    assert learning.brier(0.9, False) == pytest.approx(0.81)
    assert learning.yield_error(0.8, 0.7) == pytest.approx(0.1)


def test_isotonic_calibration_monotone():
    pairs = [(i / 100, 1.0 if i > 55 else 0.0) for i in range(0, 100, 2)]
    knots = learning.fit_isotonic(pairs)
    assert knots
    ys = [learning.calibrate(p, knots) for p in (0.1, 0.4, 0.7, 0.95)]
    assert ys == sorted(ys)  # monotone
    assert learning.calibrate(0.95, knots) > learning.calibrate(0.1, knots)


def test_isotonic_identity_below_min_samples():
    assert learning.fit_isotonic([(0.5, 1.0)] * 5) == []
    assert learning.calibrate(0.42, []) == 0.42


def test_source_trust_bounded():
    t = 0.95
    for _ in range(100):
        t = learning.update_source_trust(t, 1.0)
    assert t == learning.TRUST_BOUNDS[0]


def test_evaluation_report():
    scores = [learning.OutcomeScore("a", 0.04, 0.10, True),
              learning.OutcomeScore("b", 0.36, 0.30, False)]
    rep = learning.evaluate(scores, [(0.8, 1.0), (0.3, 0.0), (0.85, 1.0)])
    assert rep.n_outcomes == 2
    assert rep.mean_disease_brier == pytest.approx(0.2)
    assert rep.acceptance_rate == 0.5
    assert rep.calibration_bins


# ── End-to-end pipeline (offline: forces climatology fallback) ───────────────

def test_pipeline_end_to_end_offline(monkeypatch):
    """Weather API unavailable → pipeline degrades gracefully, still decides
    or abstains with governance audit — never raises."""
    from intelligence import pipeline as pl

    async def dead_api(lat, lng):
        raise RuntimeError("network unreachable")

    monkeypatch.setattr(pl, "_weather_primary", dead_api)

    async def zero_events(d):
        return 0
    monkeypatch.setattr(pl, "_regional_events", zero_events)

    s = _make_state()
    d = asyncio.run(pl.decide_irrigation(s, n_samples=150, seed=3))
    assert d.tier in ("auto", "review", "abstain")
    assert d.governance["gates"]
    # Weather fell back → fallback_policy gate must have flagged it
    wx = next(e for e in d.engine_health if e.engine == "weather")
    assert wx.status == EngineStatus.DEGRADED
    assert d.tier != "auto"  # degraded engines cap tier at review
    assert d.explanation["evidence"]
    if d.action:
        assert d.explanation["factors"]


def test_pipeline_with_vision_update(monkeypatch):
    from intelligence import pipeline as pl

    async def fake_wx(lat, lng):
        return {"daily": [{"temp_day": 31, "temp_max": 36, "temp_min": 25,
                           "rain_prob": 10, "humidity": 78}] * 7}
    monkeypatch.setattr(pl, "_weather_primary", fake_wx)

    async def zero(d):
        return 0
    monkeypatch.setattr(pl, "_regional_events", zero)

    s = _make_state()
    d = asyncio.run(pl.decide_irrigation(
        s, vision_top_k={"Blast": 0.88, "Brown Spot": 0.08},
        image_quality=0.9, n_samples=150, seed=5))
    assert s.disease.top[0] == "Blast"
    assert any("vision_onnx" in e for e in s.disease.evidence)
    assert d.governance["verdict"] == d.tier
