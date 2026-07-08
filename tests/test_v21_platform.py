"""
tests/test_v21_platform.py — V21 Learning Platform test suite.

Pure-logic, no DB / no network (same discipline as test_v20). Proves each
subsystem in isolation AND proves the flywheel end-to-end: the platform's
recommendations measurably improve as outcomes accumulate.

Run: pytest tests/test_v21_platform.py -q
"""

import random
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agrilearn.feature_store import assemble, vectorize, VECTOR_NAMES, FeatureStore
from agrilearn.knowledge_graph import KnowledgeGraph, Rel
from agrilearn.memory import DecisionMemory, embed
from agrilearn.outcome import compute_reward, TrainingPipeline
from agrilearn.params import ParamStore, LearnedConstants, IsotonicCalibrator
from agrilearn.policy import LinUCBBandit, PolicyEngine
from agrilearn.repositories import InMemoryRepo, LearningEvent
from agrilearn.repositories.base import PlatformRepo, cosine
from agrilearn.service import LearningPlatform
import intelligence.estimation as estimation
from intelligence.state import FarmState


def _state(crop="Rice", days=45, dry=True, district="Warangal"):
    s = FarmState(farm_id="f", crop=crop, days_since_planting=days, district=district)
    if dry:
        estimation.estimate(s, tmax_c=39, tmin_c=26, humidity_pct=55,
                            recent_rain_mm=[0, 0, 0], rain_prob_pct=5, forecast_rain_mm=0)
    else:
        estimation.estimate(s, tmax_c=30, tmin_c=22, humidity_pct=85,
                            recent_rain_mm=[15, 20, 18], rain_prob_pct=90, forecast_rain_mm=25)
    return s


# ── repository contract ──────────────────────────────────────────────────────

def test_inmemory_repo_satisfies_protocol():
    assert isinstance(InMemoryRepo(), PlatformRepo)


def test_cosine_basic():
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine([], [1]) == 0.0


# ── feature store ────────────────────────────────────────────────────────────

def test_feature_vector_is_fixed_length_and_normalised():
    v = vectorize(assemble(_state()))
    assert len(v) == len(VECTOR_NAMES)
    assert all(0.0 <= x <= 1.0 for x in v)


def test_feature_store_point_in_time_snapshot():
    repo = InMemoryRepo()
    fs = FeatureStore(repo)
    s = _state()
    snap = fs.snapshot(s, "dec-1")
    assert snap.decision_id == "dec-1"
    assert fs.online("f") is not None
    assert len(fs.training_frame()) == 1


# ── decision memory ──────────────────────────────────────────────────────────

def test_memory_retrieves_similar_and_builds_prior():
    repo = InMemoryRepo()
    mem = DecisionMemory(repo)
    for _ in range(10):
        did = str(uuid.uuid4())
        mem.remember(did, embed(_state(dry=True)), {"crop": "Rice"}, "irrigate_today")
        mem.record_outcome(did, 0.9, {})
    for _ in range(10):
        did = str(uuid.uuid4())
        mem.remember(did, embed(_state(dry=True)), {"crop": "Rice"}, "no_irrigation")
        mem.record_outcome(did, 0.4, {})
    prior = mem.neighbor_prior(embed(_state(dry=True)), k=12, where={"crop": "Rice"})
    assert prior.n_neighbors > 0
    assert prior.best_action() == "irrigate_today"
    assert prior.reward_for("irrigate_today") > prior.reward_for("no_irrigation")


def test_memory_ignores_unresolved_and_filters_scope():
    repo = InMemoryRepo()
    mem = DecisionMemory(repo)
    mem.remember("d1", embed(_state()), {"crop": "Rice"}, "irrigate_today")  # no outcome
    prior = mem.neighbor_prior(embed(_state()), where={"crop": "Rice"})
    assert prior.n_neighbors == 0


# ── learned params + calibration ─────────────────────────────────────────────

def test_param_scope_resolution_and_fallback():
    ps = ParamStore(InMemoryRepo())
    lc = LearnedConstants(ps)
    assert lc.stress_threshold("mid") == 60.0                    # cold default
    ps.set("stress_threshold.mid", "crop:Rice", 68.0, 40)
    assert lc.stress_threshold("mid", crop="Rice") == 68.0        # learned override
    assert lc.stress_threshold("mid", crop="Wheat") == 60.0       # unaffected niche


def test_param_versioning_increments():
    ps = ParamStore(InMemoryRepo())
    ps.set("ky_yield_response", "global", 1.1, 10)
    p2 = ps.set("ky_yield_response", "global", 1.2, 20)
    assert p2.version == 2


def test_isotonic_calibrator_needs_min_samples():
    cal = IsotonicCalibrator().fit([(0.5, 1.0)] * 5)
    assert cal.knots == []                                        # too few → identity
    assert cal.calibrate(0.7) == pytest.approx(0.7, abs=0.01)


def test_isotonic_calibrator_is_monotone():
    random.seed(0)
    pairs = [((p := random.random()), 1.0 if random.random() < p else 0.0)
             for _ in range(200)]
    cal = IsotonicCalibrator().fit(pairs)
    assert cal.knots
    ys = [cal.calibrate(x / 10) for x in range(11)]
    assert all(b >= a - 1e-6 for a, b in zip(ys, ys[1:]))         # non-decreasing


# ── policy engine / bandit ───────────────────────────────────────────────────

def test_linucb_learns_context_dependent_optimum():
    random.seed(1)
    repo = InMemoryRepo()
    bandit = LinUCBBandit(4, repo, alpha=0.5)

    def ctx(dry):
        return [1.0 if dry else 0.0, 0.0 if dry else 1.0, random.random(), 1.0]

    def reward(dry, a):
        best = "irrigate_today" if dry else "no_irrigation"
        return 0.9 if a == best else 0.25

    for _ in range(400):
        dry = random.random() < 0.5
        x = ctx(dry)
        a = bandit.recommend(x, ["irrigate_today", "no_irrigation"])
        bandit.update(x, a, reward(dry, a))

    correct = sum(bandit.recommend(ctx(d := random.random() < 0.5),
                                   ["irrigate_today", "no_irrigation"])
                  == ("irrigate_today" if d else "no_irrigation") for _ in range(200))
    assert correct / 200 > 0.9


def test_bandit_persists_and_reloads():
    repo = InMemoryRepo()
    b = LinUCBBandit(4, repo)
    b.update([1, 0, 0, 1], "irrigate_today", 0.8)
    b.save()
    b2 = LinUCBBandit(4, repo)
    assert b2.pulls("irrigate_today") >= 1


def test_policy_defers_to_model_when_cold():
    repo = InMemoryRepo()
    pe = PolicyEngine(LinUCBBandit(4, repo))
    pd = pe.decide([1, 0, 0, 1],
                   model_utility={"a": 0.6, "b": 0.5}, neighbor_n=0, model_choice="a")
    assert pd.mode == "model_only"
    assert pd.chosen_action == "a"          # never overrides the model with no evidence


# ── knowledge graph ──────────────────────────────────────────────────────────

def test_kg_seed_then_learn_overrides_prior():
    repo = InMemoryRepo()
    kg = KnowledgeGraph(repo)
    kg.seed()
    before = dict((d, w) for d, w, _ in kg.susceptible_diseases("Rice"))
    for _ in range(30):
        kg.observe("crop:Rice", Rel.SUSCEPTIBLE_TO, "disease:Bacterial Leaf Blight",
                   success=1.0)
    after = dict((d, w) for d, w, _ in kg.susceptible_diseases("Rice"))
    assert after["Bacterial Leaf Blight"] > before["Bacterial Leaf Blight"]
    assert kg.susceptible_diseases("Rice")[0][0] == "Bacterial Leaf Blight"


def test_kg_cooccurrence_pmi_positive_for_correlated():
    kg = KnowledgeGraph(InMemoryRepo())
    e = kg.observe_cooccurrence("disease:A", "disease:B", joint=40, na=45, nb=50, total=100)
    assert e.weight > 0                     # positively associated → positive npmi


# ── reward / attribution ─────────────────────────────────────────────────────

def test_reward_blends_yield_and_disease():
    r = compute_reward({"actual_yield_frac": 1.0, "disease_occurred": False,
                        "action_followed": True}, {"disease_prob": 0.1})
    assert 0.9 <= r.value <= 1.0
    assert r.attributable is True


def test_reward_not_attributable_when_advice_ignored():
    r = compute_reward({"actual_yield_frac": 0.9, "action_followed": False})
    assert r.attributable is False


# ── training pipeline ────────────────────────────────────────────────────────

def _seed_events(repo, n=120, seed=3):
    random.seed(seed)
    for _ in range(n):
        m = random.uniform(30, 90)
        y = 1.0 if m >= 55 else random.uniform(0.4, 0.75)
        pprob = random.random()
        occurred = random.random() < pprob * 0.6
        repo.append_event(LearningEvent(
            decision_id=str(uuid.uuid4()),
            context={"crop": "Rice", "district": "Warangal", "growth_stage": "mid"},
            action_key="irrigate_today",
            predicted={"disease_prob": round(pprob, 3), "soil_moisture": round(m, 1),
                       "yield_frac": 0.95, "forecast_rain_mm": 2.0},
            reward=y,
            outcome={"disease_occurred": occurred,
                     "disease_observed": "Blast" if occurred else None,
                     "actual_yield_frac": round(y, 3), "actual_rain_mm": 3.0}))


def test_training_learns_scoped_params_and_is_idempotent():
    repo = InMemoryRepo()
    ps = ParamStore(repo)
    lc = LearnedConstants(ps)
    _seed_events(repo)
    rep = TrainingPipeline(repo, ps).run()
    assert rep.n_events == 120
    # learned a per-crop stress threshold near the true breakpoint (55)
    thr = lc.stress_threshold("mid", crop="Rice")
    assert 50 <= thr <= 66
    assert lc.disease_calibration_knots(crop="Rice")            # fitted calibration
    # idempotent: consumed events are not re-trained
    assert TrainingPipeline(repo, ps).run().n_events == 0


# ── end-to-end flywheel: it must get BETTER with more outcomes ───────────────

def test_flywheel_improves_recommendation_quality():
    """
    Ground truth the platform cannot see: in DRY contexts irrigating is right;
    in WET contexts waiting is right. The physics model is intentionally noisy
    (near-tie utilities). We measure how often the platform's FINAL action
    matches ground truth before vs after learning from outcomes.
    """
    random.seed(7)
    platform = LearningPlatform()

    def truth(dry):
        return "irrigate_today" if dry else "no_irrigation"

    def make_decision(dry):
        from intelligence.state import Decision, Action
        s = _state(dry=dry)
        # near-tie model utilities → learning has room to help
        u_irr = 0.50 + random.uniform(-0.03, 0.03)
        u_wait = 0.50 + random.uniform(-0.03, 0.03)
        ranking = [{"action": "irrigate_today", "label": "Irrigate",
                    "utility": u_irr, "feasible": True, "water_litres": 20000},
                   {"action": "no_irrigation", "label": "Wait",
                    "utility": u_wait, "feasible": True, "water_litres": 0}]
        ranking.sort(key=lambda r: r["utility"], reverse=True)
        top = ranking[0]
        d = Decision(action=Action(key=top["action"], label=top["label"],
                                   water_litres=top["water_litres"]),
                     utility=top["utility"], tier="auto", ranking=ranking)
        return s, d

    def eval_accuracy(n=60):
        hits = 0
        for _ in range(n):
            dry = random.random() < 0.5
            s, d = make_decision(dry)
            res = platform.recommender.suggest(s, d)
            if res.final_action == truth(dry):
                hits += 1
        return hits / n

    baseline = eval_accuracy()

    # learning phase: run decisions, then report the true outcome for each
    for _ in range(500):
        dry = random.random() < 0.5
        s, d = make_decision(dry)
        res = platform.recommender.suggest(s, d)
        platform.recommender.commit(s, d, provenance=res.provenance)
        chosen = res.final_action
        reward = 0.9 if chosen == truth(dry) else 0.2
        platform.on_outcome(d.decision_id,
                            {"action_followed": True, "actual_yield_frac": reward})

    learned = eval_accuracy()
    assert learned > baseline + 0.15, f"no improvement: {baseline:.2f} -> {learned:.2f}"
    assert learned > 0.8, f"final accuracy too low: {learned:.2f}"


def test_platform_flywheel_stats_reflect_activity():
    platform = LearningPlatform()
    from intelligence.state import Decision, Action
    s = _state()
    d = Decision(action=Action(key="irrigate_today", label="Irrigate"),
                 tier="auto",
                 ranking=[{"action": "irrigate_today", "label": "Irrigate",
                           "utility": 0.6, "feasible": True}])
    platform.recommender.observe_and_recommend(s, d)
    platform.on_outcome(d.decision_id, {"action_followed": True,
                                        "actual_yield_frac": 0.9})
    stats = platform.flywheel_stats()
    assert stats["decisions_remembered"] == 1
    assert stats["outcomes_resolved"] == 1
    assert stats["learning_events"] == 1
