"""
tests/test_v29_validation.py — V29 Scientific Validation Framework test suite.

Pure-logic, no DB / no network. Cross-checks metric implementations against
hand-computed values, verifies calibration/regression/agronomic metrics, the
Welch t-test significance, reproducible benchmarks, the evaluation engine, and
that reports + dashboards are generated automatically.

Run: pytest tests/test_v29_validation.py -q
"""

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from validation.datasets import get_benchmark, BENCHMARKS
from validation.evaluation import EvaluationEngine
from validation.field_trial import FieldTrial
from validation.metrics.agronomic import roi, water_savings, yield_improvement
from validation.metrics.calibration import calibration_report, ece, brier_score
from validation.metrics.classification import classification_report, binary_prf
from validation.metrics.regression import regression_report
from validation.report import markdown_report
from validation.dashboard import html_dashboard
from validation.service import ValidationService
from validation.stats import betai, welch_ttest


# ── classification metrics (hand-checked) ────────────────────────────────────

def test_precision_recall_f1_known_values():
    # TP=2, FP=1, FN=1 → P=R=F1=2/3
    r = binary_prf([1, 1, 1, 0, 0], [1, 1, 0, 0, 1])
    assert r["precision"] == pytest.approx(0.6667, abs=1e-3)
    assert r["recall"] == pytest.approx(0.6667, abs=1e-3)
    assert r["f1"] == pytest.approx(0.6667, abs=1e-3)


def test_perfect_and_confusion():
    r = classification_report(["A", "B", "C"], ["A", "B", "C"])
    assert r["accuracy"] == 1.0 and r["macro"]["f1"] == 1.0
    r2 = classification_report(["A", "A"], ["A", "B"])
    assert r2["confusion_matrix"][0] == [1, 1]


# ── calibration ──────────────────────────────────────────────────────────────

def test_calibration_detects_overconfidence():
    random.seed(0)
    # overconfident: says p, occurs at 0.5p
    probs = [random.random() for _ in range(2000)]
    outs = [1 if random.random() < 0.5 * p else 0 for p in probs]
    rep = calibration_report(probs, outs)
    assert rep["ece"] > 0.1                       # miscalibrated
    assert rep["mean_confidence"] > rep["observed_accuracy"]


def test_calibration_low_ece_when_calibrated():
    random.seed(1)
    probs = [random.random() for _ in range(3000)]
    outs = [1 if random.random() < p else 0 for p in probs]
    assert ece(probs, outs) < 0.05
    assert 0 <= brier_score(probs, outs) <= 0.3


# ── regression ───────────────────────────────────────────────────────────────

def test_regression_metrics():
    r = regression_report([1.0, 2.0, 3.0], [1.0, 2.0, 3.0])
    assert r["mae"] == 0 and r["r2"] == 1.0
    r2 = regression_report([1.0, 2.0, 3.0], [1.1, 2.1, 2.9])
    assert r2["mae"] == pytest.approx(0.1, abs=1e-6) and r2["r2"] > 0.9


# ── agronomic metrics ────────────────────────────────────────────────────────

def test_yield_water_roi_metrics():
    yi = yield_improvement([0.88, 0.86, 0.9, 0.84], [0.78, 0.76, 0.8, 0.74])
    assert yi["pct_improvement"] > 10 and len(yi["ci95"]) == 2
    ws = water_savings([18000, 17000, 19000], [24000, 25000, 23000])
    assert ws["pct_saved"] > 20 and ws["litres_saved"] > 0
    r = roi([5000, 5500, 6000], [1000, 1000, 1000])
    assert r["roi_ratio"] > 3


# ── significance testing ─────────────────────────────────────────────────────

def test_betai_and_welch_ttest():
    assert betai(2, 2, 0.5) == pytest.approx(0.5, abs=1e-4)   # symmetric
    a = [0.85, 0.88, 0.9, 0.83, 0.86, 0.87, 0.89, 0.84]
    b = [0.74, 0.76, 0.72, 0.75, 0.73, 0.77, 0.71, 0.78]
    tt = welch_ttest(a, b)
    assert tt.significant and tt.p_value < 0.001
    random.seed(3)
    c = [random.gauss(0.8, 0.05) for _ in range(30)]
    d = [random.gauss(0.8, 0.05) for _ in range(30)]
    assert not welch_ttest(c, d).significant


# ── benchmarks + evaluation engine ───────────────────────────────────────────

def test_benchmarks_are_reproducible():
    a = get_benchmark("disease_classification", n=100, seed=5)
    b = get_benchmark("disease_classification", n=100, seed=5)
    assert a.labels() == b.labels()               # deterministic
    assert set(BENCHMARKS) == {"yield_prediction", "irrigation_decision",
                               "disease_classification", "calibration"}


def test_evaluation_engine_scores_predictor():
    from validation.datasets import _DISEASE_RULES
    ds = get_benchmark("disease_classification", n=300)

    def clf(f):
        for name, rule in _DISEASE_RULES:
            if rule(f["humidity_pct"], f["temp_c"]):
                return name
        return "Healthy"
    res = EvaluationEngine().evaluate_predictor(clf, ds)
    assert res.task == "classification"
    assert res.metrics["accuracy"] > 0.85         # rule recovers noisy labels
    assert res.headline["macro_f1"] is not None


def test_evaluation_engine_calibration_benchmark():
    ds = get_benchmark("calibration", n=600, miscalibration=0.6)
    res = EvaluationEngine().evaluate_predictor(None, ds)
    assert res.task == "calibration"
    assert res.metrics["mean_confidence"] > res.metrics["observed_accuracy"]


# ── field trial ──────────────────────────────────────────────────────────────

def test_field_trial_detects_significant_effect():
    ft = FieldTrial("t", seed=1)
    rng = random.Random(0)
    for i in range(40):
        ft.enroll(f"t{i}", arm="treatment", yield_frac=rng.gauss(0.87, 0.03),
                  water_litres=rng.gauss(18000, 1200), revenue=rng.gauss(5000, 500),
                  cost=1000)
        ft.enroll(f"c{i}", arm="control", yield_frac=rng.gauss(0.77, 0.03),
                  water_litres=rng.gauss(24000, 1200))
    a = ft.analyze()
    assert a["yield_improvement"]["significant"]
    assert a["yield_improvement"]["pct_improvement"] > 8
    assert a["water_savings"]["litres_saved"] > 0


# ── reports + dashboards generated automatically ─────────────────────────────

def test_report_and_dashboard_generation(tmp_path):
    svc = ValidationService()
    bundle = {"evaluations": svc.run_benchmarks(sizes={"yield_prediction": 120,
              "irrigation_decision": 80, "disease_classification": 120,
              "calibration": 200}),
              "trial": svc.simulate_field_trial(n=40)}
    md = markdown_report(bundle)
    assert "# CropDoctor Validation Report" in md and "Field Trial" in md
    html = html_dashboard(bundle)
    assert "<svg" in html and "class='card'" in html
    p = tmp_path / "dash.html"
    from validation.dashboard import save_dashboard
    save_dashboard(bundle, str(p))
    assert p.exists() and p.stat().st_size > 1000


def test_full_validation_writes_artifacts(tmp_path):
    out = ValidationService().full_validation(out_dir=str(tmp_path), trial=True)
    assert Path(out["report"]).exists() and Path(out["dashboard"]).exists()
    assert "evaluations" in out["bundle"] and out["headline"]
