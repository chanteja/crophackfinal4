"""
foundation/adapters.py — per-domain adapters on the FROZEN embedding.

The foundation-model pattern: pretrain one shared encoder, freeze it, and attach
small, cheap, independently-trainable heads ("adapters") per domain. Benefits:

  • a domain can be re-fit on its own data without touching the encoder or the
    other domains (no catastrophic interference);
  • a brand-new domain (e.g. "pest") is added by training one adapter on the
    existing embedding — no re-pretraining;
  • adapters update online for continual improvement.

Each adapter is a linear map on the H-dim embedding, warm-started from the
encoder's pretrained head so it predicts sensibly from step one.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np


class DomainAdapter:
    def __init__(self, name: str, hidden: int) -> None:
        self.name = name
        self.w = np.zeros(hidden)
        self.b = 0.0
        self.n_updates = 0

    # warm-start from a pretrained encoder head column (standardised → raw)
    def init_from_head(self, wt_col: np.ndarray, bt_col: float,
                       y_mean: float, y_std: float) -> "DomainAdapter":
        self.w = np.asarray(wt_col, dtype=float) * y_std
        self.b = float(bt_col) * y_std + y_mean
        return self

    def predict(self, Z: np.ndarray) -> np.ndarray:
        Z = np.atleast_2d(np.asarray(Z, dtype=float))
        return Z @ self.w + self.b

    def predict_one(self, z: np.ndarray) -> float:
        return float(np.asarray(z, dtype=float) @ self.w + self.b)

    # batch (re)fit via ridge regression on the frozen embedding
    def fit(self, Z: np.ndarray, y: np.ndarray, ridge: float = 1.0) -> "DomainAdapter":
        Z = np.atleast_2d(np.asarray(Z, dtype=float))
        y = np.asarray(y, dtype=float)
        Zb = np.hstack([Z, np.ones((len(Z), 1))])
        H = Zb.shape[1]
        reg = ridge * np.eye(H)
        reg[-1, -1] = 0.0                          # don't regularise the bias
        theta = np.linalg.solve(Zb.T @ Zb + reg, Zb.T @ y)
        self.w, self.b = theta[:-1], float(theta[-1])
        self.n_updates += len(Z)
        return self

    # online update (continual improvement): one SGD step
    def partial_update(self, z: np.ndarray, y: float, lr: float = 0.05) -> float:
        z = np.asarray(z, dtype=float)
        pred = float(z @ self.w + self.b)
        err = pred - float(y)
        self.w -= lr * err * z
        self.b -= lr * err
        self.n_updates += 1
        return abs(err)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "w": self.w.tolist(), "b": self.b,
                "n_updates": self.n_updates}

    @classmethod
    def from_dict(cls, d: dict) -> "DomainAdapter":
        a = cls(d["name"], len(d["w"]))
        a.w = np.asarray(d["w"], dtype=float)
        a.b = float(d["b"])
        a.n_updates = d.get("n_updates", 0)
        return a
