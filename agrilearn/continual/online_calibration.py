"""
agrilearn/continual/online_calibration.py — calibration that updates per outcome.

The V21 isotonic calibrator is a *batch* fit (needs ≥30 samples, refit
nightly). This is its *online* complement: a Platt-scaling logistic map
sigmoid(a·logit(p)+b) updated by one SGD step on log-loss for every single
ground-truth label. It starts at identity (a=1, b=0), so before it has seen
anything it does no harm, and it adapts continuously between batch refits —
the "online calibration" leg of the self-improving loop.

Reliability bins are maintained alongside to report Expected Calibration Error
(ECE) cheaply and incrementally. State serialises to a repo blob so it survives
restarts and is captured in model checkpoints.
"""

from __future__ import annotations

import math
from typing import Any, Optional

_EPS = 1e-6
_N_BINS = 10


def _logit(p: float) -> float:
    p = min(1 - _EPS, max(_EPS, p))
    return math.log(p / (1 - p))


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


class OnlineCalibrator:
    def __init__(self, a: float = 1.0, b: float = 0.0, n: int = 0,
                 bins: Optional[list[list[float]]] = None, lr: float = 0.05) -> None:
        self.a = a
        self.b = b
        self.n = n
        self.lr = lr
        # each bin: [sum_pred, sum_label, count]
        self.bins = bins or [[0.0, 0.0, 0.0] for _ in range(_N_BINS)]

    def calibrate(self, p: float) -> float:
        return round(min(0.99, max(0.01, _sigmoid(self.a * _logit(p) + self.b))), 4)

    def update(self, pred: float, label: float) -> None:
        z = _logit(pred)
        yhat = _sigmoid(self.a * z + self.b)
        err = yhat - float(label)
        # decaying learning rate for stability as evidence grows
        lr = self.lr / (1.0 + 0.001 * self.n)
        self.a -= lr * err * z
        self.b -= lr * err
        self.a = min(5.0, max(0.05, self.a))       # keep the map sane/monotone
        self.n += 1
        # bin the CALIBRATED prediction so ece() reflects post-calibration
        # reliability (how well the current map matches reality).
        cp = _sigmoid(self.a * z + self.b)
        b = min(_N_BINS - 1, int(cp * _N_BINS))
        self.bins[b][0] += cp
        self.bins[b][1] += float(label)
        self.bins[b][2] += 1.0

    def ece(self) -> float:
        total = sum(b[2] for b in self.bins)
        if total == 0:
            return 0.0
        e = 0.0
        for s_pred, s_lab, c in self.bins:
            if c > 0:
                conf = s_pred / c
                acc = s_lab / c
                e += (c / total) * abs(conf - acc)
        return round(e, 4)

    # ── persistence ───────────────────────────────────────────────────────
    def to_dict(self) -> dict[str, Any]:
        return {"a": self.a, "b": self.b, "n": self.n, "lr": self.lr, "bins": self.bins}

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "OnlineCalibrator":
        if not d:
            return cls()
        return cls(a=d.get("a", 1.0), b=d.get("b", 0.0), n=d.get("n", 0),
                   bins=d.get("bins"), lr=d.get("lr", 0.05))
