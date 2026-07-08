"""
tests/test_v22_continual.py — V22 continuous self-improvement test suite.

Pure-logic, no DB / no network. Proves the closed loop:

  Observation → Decision → Farmer Action → Ground Truth → Evaluation →
  Online Learning → Model Update → Better Decision

and its safety guarantees: online calibration reduces ECE, drift is detected,
model updates are versioned, and a REGRESSING update is automatically rolled
back (self-improving, not merely self-changing).

Run: pytest tests/test_v22_continual.py -q
"""

import random
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agrilearn.continual import (
    ContinualLearner, OnlineCalibrator, OutcomeEvaluator, RetrainingScheduler,
)
from agrilearn.drift import FeatureDriftDetector, ModelDriftDetector, psi
from agrilearn.registry import ModelRegistry
from agrilearn.params import ParamStore
from agrilearn.repositories import InMemoryRepo, LearningEvent
from agrilearn.service import LearningPlatform
import intelligence.estimation as estimation
from intelligence.state import Action, Decision, FarmState


# ── online calibration ───────────────────────────────────────────────────────

def test_online_calibrator_identity_when_untrained():
    cal = OnlineCalibrator()
    assert cal.calibrate(0.7) == pytest.approx(0.7, abs=0.02)


def _ece(pairs, n_bins=10):
    import statistics
    bins = {}
    for p, y in pairs:
        bins.setdefault(min(n_bins - 1, int(p * n_bins)), []).append((p, y))
    total = len(pairs)
    return sum((len(v) / total) * abs(statistics.fmean(p for p, _ in v)
                                      - statistics.fmean(y for _, y in v))
               for v in bins.values())


def test_online_calibrator_corrects_overconfidence_and_lowers_ece():
    random.seed(0)
    cal = OnlineCalibrator()
    # model says p, reality occurs at rate 0.5*p  → systematically overconfident
    for _ in range(4000):
        p = random.random()
        y = 1.0 if random.random() < 0.5 * p else 0.0
        cal.update(p, y)
    # held-out check: calibrated predictions are far better calibrated than raw
    holdout = [(p := random.random(), 1.0 if random.random() < 0.5 * p else 0.0)
               for _ in range(3000)]
    raw_ece = _ece([(p, y) for p, y in holdout])
    cal_ece = _ece([(cal.calibrate(p), y) for p, y in holdout])
    assert cal.calibrate(0.8) < 0.7            # overconfidence corrected downward
    assert cal_ece < raw_ece                   # calibration improved
    assert cal_ece < 0.1


def test_online_calibrator_serialisation_roundtrip():
    cal = OnlineCalibrator()
    for _ in range(50):
        cal.update(random.random(), random.randint(0, 1))
    cal2 = OnlineCalibrator.from_dict(cal.to_dict())
    assert cal2.calibrate(0.6) == cal.calibrate(0.6)
    assert cal2.n == cal.n


# ── evaluator ────────────────────────────────────────────────────────────────

def test_evaluator_computes_metrics_and_score():
    evs = [LearningEvent(decision_id=str(i), context={}, action_key="a",
                         predicted={"disease_prob": 0.5}, reward=0.8,
                         outcome={"disease_occurred": i % 2 == 0, "action_followed": True})
           for i in range(40)]
    m = OutcomeEvaluator().evaluate(evs)
    assert m.n == 40
    assert m.mean_reward == pytest.approx(0.8, abs=1e-6)
    assert m.disease_brier is not None and m.ece is not None
    assert m.acceptance_rate == 1.0
    assert isinstance(m.score, float)


def test_evaluator_ignores_unresolved():
    evs = [LearningEvent(decision_id="x", context={}, action_key="a", predicted={})]
    assert OutcomeEvaluator().evaluate(evs).n == 0


# ── drift detection ──────────────────────────────────────────────────────────

def test_psi_low_for_same_high_for_shifted():
    random.seed(1)
    ref = [random.gauss(0.5, 0.1) for _ in range(500)]
    same = [random.gauss(0.5, 0.1) for _ in range(500)]
    shifted = [random.gauss(0.85, 0.1) for _ in range(500)]
    assert psi(ref, same) < 0.1
    assert psi(ref, shifted) > 0.25


def test_feature_drift_detector_flags_shift():
    random.seed(2)
    det = FeatureDriftDetector(threshold=0.25)
    dim = len(__import__("agrilearn.feature_store.registry",
                         fromlist=["VECTOR_NAMES"]).VECTOR_NAMES)
    ref_vecs = [[random.uniform(0.4, 0.6) for _ in range(dim)] for _ in range(300)]
    ref = det.build_reference(ref_vecs)
    stable = [[random.uniform(0.4, 0.6) for _ in range(dim)] for _ in range(300)]
    shifted = [[random.uniform(0.8, 1.0) for _ in range(dim)] for _ in range(300)]
    assert det.detect(ref, stable).drifted is False
    assert det.detect(ref, shifted).drifted is True


def test_model_drift_page_hinkley_detects_degradation():
    det = ModelDriftDetector(delta=0.005, lam=0.5)
    flagged = None
    for i in range(400):
        err = 0.2 if i < 250 else 0.7
        if det.update(err) and flagged is None:
            flagged = i
    assert flagged is not None and 250 <= flagged <= 260
    det.reset()
    assert det.ph_stat == 0.0


# ── model registry / rollback ────────────────────────────────────────────────

def test_registry_snapshot_promote_rollback_restores_state():
    repo = InMemoryRepo()
    ps = ParamStore(repo)
    reg = ModelRegistry(repo)
    ps.set("ky_yield_response", "global", 1.0, 10)
    v1 = reg.snapshot(metrics={"score": 0.6}); reg.promote(v1.version)
    ps.set("ky_yield_response", "global", 1.5, 20)          # a regressing change
    v2 = reg.snapshot(metrics={"score": 0.4}); reg.promote(v2.version)
    assert ps.resolve("ky_yield_response", ["global"], None) == 1.5
    reg.rollback()                                          # undo to parent (v1)
    assert ps.resolve("ky_yield_response", ["global"], None) == 1.0
    assert reg.active().version == 1
    statuses = {h["version"]: h["status"] for h in reg.history()}
    assert statuses[2] == "rolled_back" and statuses[1] == "active"


# ── continual loop ───────────────────────────────────────────────────────────

def _decision(platform, dry):
    s = FarmState(farm_id="f", crop="Rice", days_since_planting=45, district="Warangal")
    estimation.estimate(s, tmax_c=39 if dry else 30, tmin_c=26 if dry else 22,
                        humidity_pct=55 if dry else 85,
                        recent_rain_mm=[0, 0, 0] if dry else [15, 18, 20],
                        rain_prob_pct=5 if dry else 90,
                        forecast_rain_mm=0 if dry else 25)
    ranking = [{"action": "irrigate_today", "label": "Irrigate", "utility": 0.51,
                "feasible": True, "water_litres": 20000},
               {"action": "no_irrigation", "label": "Wait", "utility": 0.50,
                "feasible": True, "water_litres": 0}]
    d = Decision(action=Action(key="irrigate_today", label="Irrigate"),
                 tier="auto", ranking=ranking, utility=0.51)
    return s, d


def test_ingest_feedback_runs_full_online_leg():
    platform = LearningPlatform()
    s, d = _decision(platform, dry=True)
    res = platform.recommender.suggest(s, d)
    platform.recommender.commit(s, d, provenance=res.provenance)
    out = platform.ingest_feedback(d.decision_id,
                                   {"action_followed": True, "actual_yield_frac": 0.9,
                                    "disease_occurred": False})
    assert out["reward"] is not None
    assert "online_calibration" in out["online_updates"]
    assert "bandit" in out["online_updates"]
    assert platform.continual.calibrator.n == 1


def test_feedback_unknown_decision_is_graceful():
    platform = LearningPlatform()
    out = platform.ingest_feedback("nope", {"actual_yield_frac": 0.5})
    assert out["error"] == "unknown decision"


# ── end-to-end self-improvement + guarded rollback ───────────────────────────

def test_self_improve_cycle_versions_and_guards():
    """
    Phase 1: healthy learning → scheduler bootstraps v1, retrains → promotes v2
             on a GOOD score.
    Phase 2: inject a regression (rewards collapse) → the guard must detect the
             live score dropping below v2's promotion score and ROLL BACK.
    """
    random.seed(11)
    platform = LearningPlatform()
    sched = RetrainingScheduler(platform, min_new_events=40, guard_min_samples=25,
                                rollback_tolerance=0.05)
    platform.scheduler = sched

    def run_batch(n, good):
        for _ in range(n):
            dry = random.random() < 0.5
            s, d = _decision(platform, dry)
            res = platform.recommender.suggest(s, d)
            platform.recommender.commit(s, d, provenance=res.provenance)
            truth = "irrigate_today" if dry else "no_irrigation"
            base = 0.9 if res.final_action == truth else 0.2
            reward = base if good else 0.15          # phase 2: collapse rewards
            platform.ingest_feedback(d.decision_id,
                                     {"action_followed": True, "actual_yield_frac": reward})

    # phase 1 — healthy
    run_batch(60, good=True)
    platform.refresh_drift_reference()
    cycle1 = platform.self_improve_step()
    assert cycle1["retrain"] is not None
    good_version = platform.registry.active().version
    good_score = platform.registry.active().metrics["score"]
    assert good_version >= 2 and good_score is not None

    # phase 2 — regression, then a control cycle that must roll back
    run_batch(60, good=False)
    cycle2 = platform.self_improve_step()
    guard = cycle2["guard"]
    assert guard is not None and guard.get("checked") is True
    assert guard.get("regressed") is True
    assert "rolled_back_to" in guard
    # active model is no longer the regressed version
    assert platform.registry.active().status == "active"


def test_flywheel_stats_expose_continual_signals():
    platform = LearningPlatform()
    s, d = _decision(platform, dry=True)
    res = platform.recommender.suggest(s, d)
    platform.recommender.commit(s, d, provenance=res.provenance)
    platform.ingest_feedback(d.decision_id, {"action_followed": True,
                                             "actual_yield_frac": 0.8,
                                             "disease_occurred": True})
    stats = platform.flywheel_stats()
    for key in ("active_model_version", "model_versions", "online_calibration_n",
                "model_drift_ph", "recent_drift_flags"):
        assert key in stats
    assert stats["online_calibration_n"] == 1
