"""
tests/test_v25_causal.py — V25 Causal Reasoning test suite.

Pure-logic, no DB / no network. Proves the three rungs of causation and the
product questions: SCM consistency, the do-operator, abduction-based
counterfactuals, intervention monotonicity, treatment-effect estimation
(model-based ATE + data-based backdoor adjustment), root-cause attribution,
and the why / what-if Q&A.

Run: pytest tests/test_v25_causal.py -q
"""

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from causal.effects import TreatmentEffectEstimator
from causal.graph import CauseGraph
from causal.intervention import InterventionAnalysis
from causal.counterfactual import CounterfactualEngine
from causal.rootcause import RootCauseAnalyzer
from causal.scm_agri import build_agri_scm, context_from
from causal.service import CausalEngine


def _scm():
    return build_agri_scm(crop="Rice", soil_type="Loamy", stage="mid")


def _dry_ctx(**over):
    base = dict(temp_c=37, rain_mm=1, irrigation_mm=0, humidity_pct=60,
                start_moisture_pct=52, fertilizer_delay_days=0)
    base.update(over)
    return context_from(**base)


# ── cause graph ──────────────────────────────────────────────────────────────

def test_graph_structure_and_ancestry():
    g = _scm().graph
    assert "temp_c" in g.ancestors("yield")
    assert "yield" in g.descendants("irrigation_mm")
    assert g.directed_paths("irrigation_mm", "yield")[0] == \
        ["irrigation_mm", "soil_moisture", "water_stress", "yield"]
    assert g.topo_order().index("soil_moisture") < g.topo_order().index("yield")


def test_d_separation():
    g = _scm().graph
    assert g.d_separated("temp_c", "rain_mm")                       # independent roots
    assert not g.d_separated("irrigation_mm", "yield")             # open causal path
    assert g.d_separated("irrigation_mm", "yield", {"soil_moisture"})  # blocked


# ── SCM: prediction, do, counterfactual ──────────────────────────────────────

def test_scm_counterfactual_consistency():
    scm = _scm()
    base = scm.evaluate(_dry_ctx())
    cf = scm.counterfactual(base, do={})
    for k in base:
        assert cf[k] == pytest.approx(base[k], abs=1e-9)


def test_abduction_preserves_unit_specific_residual():
    scm = _scm()
    base = scm.evaluate(_dry_ctx())
    obs = {**base, "yield": base["yield"] - 0.1}       # unexplained loss on THIS farm
    # counterfactual with no intervention reproduces the observed (residual kept)
    assert scm.counterfactual(obs, do={})["yield"] == pytest.approx(obs["yield"], abs=1e-9)
    # under an intervention the residual is carried along
    cf = scm.counterfactual(obs, do={"irrigation_mm": 50})
    base_cf = scm.counterfactual(base, do={"irrigation_mm": 50})
    assert cf["yield"] == pytest.approx(base_cf["yield"] - 0.1, abs=1e-6)


def test_do_operator_changes_outcome_via_mechanism():
    scm = _scm()
    ctx = _dry_ctx()
    base = scm.evaluate(ctx)["yield"]
    more = scm.evaluate(ctx, do={"irrigation_mm": 50})["yield"]
    assert more > base                                  # irrigation raises yield
    # intervening on the mediator directly also works
    no_stress = scm.evaluate(ctx, do={"water_stress": 0.0})["yield"]
    assert no_stress > base


# ── intervention analysis ────────────────────────────────────────────────────

def test_irrigation_dose_response_monotone_nondecreasing():
    ia = InterventionAnalysis(_scm())
    dr = ia.dose_response(_dry_ctx(), var="irrigation_mm",
                          values=[0, 10, 20, 30, 40, 50, 60], outcome="yield")
    ys = [r["value"] for r in dr.interventions]
    assert all(b >= a - 1e-9 for a, b in zip(ys, ys[1:]))
    assert ys[-1] > ys[0]


def test_fertilizer_delay_reduces_yield():
    ia = InterventionAnalysis(_scm())
    ctx = context_from(temp_c=30, rain_mm=15, irrigation_mm=20, humidity_pct=60,
                       start_moisture_pct=65, fertilizer_delay_days=0)
    dr = ia.dose_response(ctx, var="fertilizer_delay_days",
                          values=[0, 5, 10, 20, 30], outcome="yield")
    ys = [r["value"] for r in dr.interventions]
    assert all(b <= a + 1e-9 for a, b in zip(ys, ys[1:]))     # non-increasing
    assert ys[-1] < ys[0]


# ── counterfactual narrative ─────────────────────────────────────────────────

def test_counterfactual_query_reports_direction():
    scm = _scm()
    obs = scm.evaluate(_dry_ctx())
    res = CounterfactualEngine(scm).query(obs, do={"irrigation_mm": 50}, outcome="yield")
    assert res.delta > 0 and "higher" in res.narrative


# ── treatment effects ────────────────────────────────────────────────────────

def test_scm_ate_positive_for_irrigation():
    est = TreatmentEffectEstimator(_scm())

    def sampler(rng):
        return context_from(temp_c=rng.uniform(28, 40), rain_mm=rng.uniform(0, 20),
                            humidity_pct=rng.uniform(45, 90),
                            start_moisture_pct=rng.uniform(40, 68))
    ate = est.ate_scm(treatment="irrigation_mm", treat=40, control=0,
                      outcome="yield", sampler=sampler, n=600)
    assert ate.ate > 0.05
    assert ate.ci95[0] <= ate.ate <= ate.ci95[1]


def test_backdoor_adjustment_reduces_confounding_bias():
    """Confounder Z (soil quality) drives BOTH irrigation and yield. The naive
    treated−control gap is biased; backdoor adjustment on Z recovers the true
    (smaller) effect."""
    random.seed(0)
    true_effect = 0.15
    records = []
    for _ in range(1200):
        z = random.random()                       # soil quality (confounder)
        # better soil → more likely to irrigate (confounding)
        treated = 1 if random.random() < 0.2 + 0.6 * z else 0
        # yield depends on z (confounder) AND treatment (true effect)
        y = 0.4 + 0.4 * z + true_effect * treated + random.gauss(0, 0.02)
        records.append({"irrigation_mm": treated, "yield": y, "z": z})
    est = TreatmentEffectEstimator()
    naive = est.ate_backdoor(records, treatment="irrigation_mm", outcome="yield",
                             adjustment=[])                     # no adjustment → biased
    adjusted = est.ate_backdoor(records, treatment="irrigation_mm", outcome="yield",
                                adjustment=["z"], bins=5)       # adjust for confounder
    assert naive.ate > adjusted.ate                             # bias removed downward
    assert abs(adjusted.ate - true_effect) < abs(naive.ate - true_effect)


# ── root cause analysis ──────────────────────────────────────────────────────

def test_root_cause_identifies_dominant_cause_and_fix_helps():
    scm = _scm()
    obs = scm.evaluate(_dry_ctx(temp_c=38, start_moisture_pct=45, fertilizer_delay_days=10))
    report = RootCauseAnalyzer(scm).analyze(obs, outcome="yield")
    assert report.but_for is not None
    assert report.but_for.attributable_gain > 0
    # repairing the but-for cause actually improves the counterfactual yield
    cf = scm.counterfactual(obs, do={report.but_for.cause: report.but_for.healthy_value})
    assert cf["yield"] > obs["yield"]
    # shares sum to ~1
    assert abs(sum(c.share for c in report.causes) - 1.0) < 2e-3  # per-share rounding


# ── the four product questions (service) ─────────────────────────────────────

def test_why_answers_with_cause_and_recommendation():
    eng = CausalEngine(stage="mid")
    w = eng.why(temp_c=38, rain_mm=1, irrigation_mm=0, humidity_pct=85,
                start_moisture_pct=48, fertilizer_delay_days=12)
    assert w["but_for_cause"] is not None
    assert "biggest cause" in w["answer"]
    assert w["recommended_intervention"]["cause"] in ("irrigation_mm",
                                                      "fertilizer_delay_days")


def test_what_if_irrigation_and_fertilizer_delay():
    eng = CausalEngine(stage="mid")
    dry = dict(temp_c=37, rain_mm=1, irrigation_mm=0, humidity_pct=60,
               start_moisture_pct=50, fertilizer_delay_days=0)
    wi = eng.what_if_irrigation(50, **dry)
    assert wi["delta"] > 0 and wi["dose_response"]
    good = dict(temp_c=30, rain_mm=15, irrigation_mm=20, humidity_pct=60,
                start_moisture_pct=65, fertilizer_delay_days=0)
    wf = eng.what_if_fertilizer_delay(20, **good)
    assert wf["delta"] < 0                                       # delay hurts yield


def test_what_caused_intermediate_variable():
    eng = CausalEngine(stage="mid")
    wc = eng.what_caused("water_stress", temp_c=38, rain_mm=1, irrigation_mm=0,
                         start_moisture_pct=45)
    assert wc["factual"] >= 0.0


def test_graph_endpoint_shape():
    g = CausalEngine().graph()
    assert "yield" in g["nodes"] and ("irrigation_mm", "soil_moisture") in g["edges"]
    assert "irrigation_mm" in g["exogenous"] and "yield" in g["endogenous"]
