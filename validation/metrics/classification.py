"""
validation/metrics/classification.py — precision, recall, F1 (multi-class).

Confusion-matrix-based, with per-class precision/recall/F1 and macro / micro /
weighted aggregates — the standard suite for the disease classifier and the
irrigation-decision evaluator. Pure Python (no sklearn dependency) so it runs
anywhere; the tests cross-check the numbers against hand-computed values.
"""

from __future__ import annotations

from typing import Any, Optional


def confusion_matrix(y_true: list, y_pred: list,
                     labels: Optional[list] = None) -> dict[str, Any]:
    labels = labels or sorted(set(y_true) | set(y_pred), key=str)
    idx = {l: i for i, l in enumerate(labels)}
    n = len(labels)
    mat = [[0] * n for _ in range(n)]
    for t, p in zip(y_true, y_pred):
        if t in idx and p in idx:
            mat[idx[t]][idx[p]] += 1
    return {"labels": labels, "matrix": mat}


def _prf_for(mat: list[list[int]], i: int) -> tuple[float, float, float, int]:
    tp = mat[i][i]
    fp = sum(mat[r][i] for r in range(len(mat))) - tp
    fn = sum(mat[i]) - tp
    support = sum(mat[i])
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if (precision + recall) else 0.0)
    return precision, recall, f1, support


def classification_report(y_true: list, y_pred: list,
                          labels: Optional[list] = None) -> dict[str, Any]:
    cm = confusion_matrix(y_true, y_pred, labels)
    labels, mat = cm["labels"], cm["matrix"]
    per_class: dict[str, dict] = {}
    tp_total = sum(mat[i][i] for i in range(len(labels)))
    n_total = sum(sum(row) for row in mat)
    macro_p = macro_r = macro_f = 0.0
    weighted_f = 0.0
    for i, lab in enumerate(labels):
        p, r, f, sup = _prf_for(mat, i)
        per_class[str(lab)] = {"precision": round(p, 4), "recall": round(r, 4),
                               "f1": round(f, 4), "support": sup}
        macro_p += p; macro_r += r; macro_f += f
        weighted_f += f * sup
    k = len(labels) or 1
    return {
        "labels": [str(l) for l in labels],
        "confusion_matrix": mat,
        "accuracy": round(tp_total / n_total, 4) if n_total else 0.0,
        "per_class": per_class,
        "macro": {"precision": round(macro_p / k, 4), "recall": round(macro_r / k, 4),
                  "f1": round(macro_f / k, 4)},
        "micro": {"precision": round(tp_total / n_total, 4) if n_total else 0.0,
                  "recall": round(tp_total / n_total, 4) if n_total else 0.0,
                  "f1": round(tp_total / n_total, 4) if n_total else 0.0},
        "weighted": {"f1": round(weighted_f / n_total, 4) if n_total else 0.0},
        "n": n_total,
    }


def binary_prf(y_true: list[int], y_pred: list[int], positive: int = 1) -> dict:
    rep = classification_report([1 if y == positive else 0 for y in y_true],
                                [1 if y == positive else 0 for y in y_pred],
                                labels=[1, 0])
    pc = rep["per_class"]["1"]
    return {"precision": pc["precision"], "recall": pc["recall"], "f1": pc["f1"],
            "accuracy": rep["accuracy"], "support": pc["support"]}
