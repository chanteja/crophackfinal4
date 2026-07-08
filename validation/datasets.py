"""
validation/datasets.py — reproducible benchmark datasets.

Fixed, seeded benchmarks so results are comparable across model versions — the
bedrock of scientific validation. Labels for the physical tasks (yield,
irrigation) come from the causal SCM, so ground truth is mechanism-grounded and
reproducible rather than hand-labelled. Four benchmarks ship: yield prediction
(regression), optimal-irrigation decision (classification), disease
classification, and a probability-calibration set.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable

from causal.scm_agri import build_agri_scm, context_from
from causal.intervention import InterventionAnalysis


@dataclass
class BenchmarkDataset:
    name: str
    task: str                              # regression | classification | calibration
    samples: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def features(self) -> list[dict]:
        return [s["features"] for s in self.samples]

    def labels(self) -> list:
        return [s["label"] for s in self.samples]

    def split(self, frac: float = 0.7, seed: int = 0):
        rng = random.Random(seed)
        idx = list(range(len(self.samples)))
        rng.shuffle(idx)
        cut = int(len(idx) * frac)
        tr = BenchmarkDataset(self.name + ":train", self.task,
                              [self.samples[i] for i in idx[:cut]], self.meta)
        te = BenchmarkDataset(self.name + ":test", self.task,
                              [self.samples[i] for i in idx[cut:]], self.meta)
        return tr, te


def _ctx(rng):
    return dict(temp_c=rng.uniform(24, 42), rain_mm=rng.uniform(0, 30),
               humidity_pct=rng.uniform(40, 95), irrigation_mm=0.0,
               start_moisture_pct=rng.uniform(30, 80),
               fertilizer_delay_days=rng.choice([0, 0, 5, 10, 15]))


def yield_prediction_benchmark(n: int = 400, seed: int = 1) -> BenchmarkDataset:
    rng = random.Random(seed)
    scm = build_agri_scm(stage="mid")
    samples = []
    for _ in range(n):
        c = _ctx(rng)
        y = scm.evaluate(context_from(**c))["yield"]
        samples.append({"features": c, "label": round(y, 4)})
    return BenchmarkDataset("yield_prediction", "regression", samples,
                            {"source": "causal_scm", "target": "yield_frac"})


def _irrigation_action(mm: float) -> str:
    if mm >= 35:
        return "irrigate_today"
    if mm >= 10:
        return "irrigate_half"
    return "no_irrigation"


def irrigation_decision_benchmark(n: int = 300, seed: int = 2) -> BenchmarkDataset:
    rng = random.Random(seed)
    scm = build_agri_scm(stage="mid")
    ia = InterventionAnalysis(scm)
    samples = []
    for _ in range(n):
        c = _ctx(rng)
        opt = ia.optimal(context_from(**c), var="irrigation_mm",
                         candidates=[0, 10, 20, 30, 40, 50], outcome="yield")
        samples.append({"features": c, "label": _irrigation_action(opt["best_level"])})
    return BenchmarkDataset("irrigation_decision", "classification", samples,
                            {"source": "causal_scm", "classes":
                             ["no_irrigation", "irrigate_half", "irrigate_today"]})


_DISEASE_RULES = [
    ("Late Blight", lambda h, t: h >= 80 and 10 <= t <= 22),
    ("Blast", lambda h, t: h >= 75 and 22 <= t <= 30),
    ("Rust", lambda h, t: 60 <= h < 80 and 15 <= t <= 25),
    ("Healthy", lambda h, t: h < 60),
]


def disease_classification_benchmark(n: int = 400, seed: int = 3) -> BenchmarkDataset:
    rng = random.Random(seed)
    samples = []
    for _ in range(n):
        h = rng.uniform(35, 95)
        t = rng.uniform(8, 34)
        label = "Healthy"
        for name, rule in _DISEASE_RULES:
            if rule(h, t):
                label = name
                break
        if rng.random() < 0.08:                       # label noise
            label = rng.choice([d for d, _ in _DISEASE_RULES])
        samples.append({"features": {"humidity_pct": round(h, 1),
                                     "temp_c": round(t, 1)}, "label": label})
    return BenchmarkDataset("disease_classification", "classification", samples,
                            {"classes": [d for d, _ in _DISEASE_RULES]})


def calibration_benchmark(n: int = 600, seed: int = 4, *,
                          miscalibration: float = 1.0) -> BenchmarkDataset:
    """Predicted probs + realised outcomes. miscalibration<1 → overconfident."""
    rng = random.Random(seed)
    samples = []
    for _ in range(n):
        p = rng.random()
        occurred = 1 if rng.random() < p * miscalibration else 0
        samples.append({"features": {"predicted_prob": round(p, 4)},
                        "label": occurred})
    return BenchmarkDataset("calibration", "calibration", samples,
                            {"miscalibration": miscalibration})


BENCHMARKS: dict[str, Callable[..., BenchmarkDataset]] = {
    "yield_prediction": yield_prediction_benchmark,
    "irrigation_decision": irrigation_decision_benchmark,
    "disease_classification": disease_classification_benchmark,
    "calibration": calibration_benchmark,
}


def get_benchmark(name: str, **kw) -> BenchmarkDataset:
    if name not in BENCHMARKS:
        raise ValueError(f"unknown benchmark '{name}'. Available: {list(BENCHMARKS)}")
    return BENCHMARKS[name](**kw)
