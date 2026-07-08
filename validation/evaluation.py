"""
validation/evaluation.py — the Evaluation Engine.

Runs a predictor over a benchmark and produces the appropriate metric report:
classification (P/R/F1/confusion) for decision/disease tasks, calibration
(ECE/Brier/reliability) for probabilistic outputs, regression (MAE/RMSE/R²) for
yield. A predictor is any callable ``features -> label`` (or ``(label, prob)``),
so the platform's own models — or a baseline — plug straight in.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from validation.datasets import BenchmarkDataset
from validation.metrics.calibration import calibration_report
from validation.metrics.classification import classification_report
from validation.metrics.regression import regression_report


@dataclass
class EvaluationResult:
    dataset: str
    task: str
    metrics: dict[str, Any]
    n: int
    created_at: float = field(default_factory=time.time)

    @property
    def headline(self) -> dict[str, Any]:
        m = self.metrics
        if self.task == "classification":
            return {"accuracy": m.get("accuracy"), "macro_f1": m.get("macro", {}).get("f1")}
        if self.task == "calibration":
            return {"ece": m.get("ece"), "brier": m.get("brier")}
        return {"mae": m.get("mae"), "r2": m.get("r2")}


class EvaluationEngine:
    def evaluate(self, y_true: list, y_pred: list, task: str, *,
                 probs: Optional[list[float]] = None,
                 labels: Optional[list] = None) -> dict[str, Any]:
        if task == "classification":
            return classification_report(y_true, y_pred, labels)
        if task == "calibration":
            return calibration_report(probs if probs is not None else y_pred, y_true)
        if task == "regression":
            return regression_report(y_true, y_pred)
        raise ValueError(f"unknown task '{task}'")

    def evaluate_predictor(self, predictor: Callable, dataset: BenchmarkDataset
                           ) -> EvaluationResult:
        y_true, y_pred, probs = [], [], []
        for s in dataset.samples:
            if dataset.task == "calibration":
                y_true.append(s["label"])
                probs.append(float(s["features"]["predicted_prob"]))
                continue
            out = predictor(s["features"])
            if isinstance(out, tuple):
                label, prob = out
                probs.append(prob)
            else:
                label = out
            y_pred.append(label)
            y_true.append(s["label"])
        labels = dataset.meta.get("classes")
        metrics = self.evaluate(y_true, y_pred if y_pred else probs, dataset.task,
                                probs=probs or None, labels=labels)
        return EvaluationResult(dataset=dataset.name, task=dataset.task,
                                metrics=metrics, n=len(dataset.samples))
