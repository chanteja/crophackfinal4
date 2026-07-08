"""
validation/metrics/regression.py — point-forecast metrics (e.g. yield prediction).

MAE, RMSE, R², mean bias and MAPE — the standard error suite for continuous
predictions such as expected yield fraction. Bias distinguishes systematic over/
under-prediction (which calibration or Ky-learning can fix) from random error.
"""

from __future__ import annotations

import math
from typing import Any


def regression_report(y_true: list[float], y_pred: list[float]) -> dict[str, Any]:
    n = len(y_true)
    if n == 0:
        return {"n": 0}
    errs = [p - t for t, p in zip(y_true, y_pred)]
    mae = sum(abs(e) for e in errs) / n
    rmse = math.sqrt(sum(e * e for e in errs) / n)
    bias = sum(errs) / n
    mean_t = sum(y_true) / n
    ss_tot = sum((t - mean_t) ** 2 for t in y_true)
    ss_res = sum(e * e for e in errs)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    mape = (sum(abs(e / t) for t, e in zip(y_true, errs) if t != 0)
            / sum(1 for t in y_true if t != 0)) if any(t != 0 for t in y_true) else 0.0
    return {"n": n, "mae": round(mae, 5), "rmse": round(rmse, 5),
            "bias": round(bias, 5), "r2": round(r2, 5), "mape": round(mape, 5)}
