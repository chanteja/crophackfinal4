"""
foundation/encoder.py — the embedding model (shared representation).

A compact self-contained encoder trained by SGD (numpy only, no framework):

    z = tanh(standardize(x) · W1 + b1)          the shared embedding (H-dim)
    ŷ = z · W_task + b_task                     multi-task domain predictions
    x̂ = z · W_dec  + b_dec                      reconstruction (self-supervision)

Training jointly minimises multi-task prediction error AND reconstruction error,
so the embedding is both *predictive across every domain* and *faithful to the
input* — the essence of representation learning. After pretraining the encoder is
frozen and shared; domains attach lightweight adapters to ``z``. Everything
serialises to plain lists, so the model persists as JSON.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np


class FoundationEncoder:
    def __init__(self, input_dim: int, hidden: int = 24, n_tasks: int = 7,
                 seed: int = 7) -> None:
        self.D, self.H, self.T = input_dim, hidden, n_tasks
        rng = np.random.default_rng(seed)
        s = 1.0 / np.sqrt(input_dim)
        self.W1 = rng.uniform(-s, s, (input_dim, hidden))
        self.b1 = np.zeros(hidden)
        sh = 1.0 / np.sqrt(hidden)
        self.Wt = rng.uniform(-sh, sh, (hidden, n_tasks))
        self.bt = np.zeros(n_tasks)
        self.Wd = rng.uniform(-sh, sh, (hidden, input_dim))
        self.bd = np.zeros(input_dim)
        self.x_mean = np.zeros(input_dim)
        self.x_std = np.ones(input_dim)
        self.y_mean = np.zeros(n_tasks)
        self.y_std = np.ones(n_tasks)
        self.history: list[float] = []

    # ── scaling ───────────────────────────────────────────────────────────
    def _xs(self, X):
        return (X - self.x_mean) / self.x_std

    def _fit_scalers(self, X, Y):
        self.x_mean, self.x_std = X.mean(0), X.std(0) + 1e-6
        self.y_mean, self.y_std = Y.mean(0), Y.std(0) + 1e-6

    # ── inference ─────────────────────────────────────────────────────────
    def encode(self, X) -> np.ndarray:
        X = np.atleast_2d(np.asarray(X, dtype=float))
        return np.tanh(self._xs(X) @ self.W1 + self.b1)

    def predict_tasks(self, X) -> np.ndarray:
        z = self.encode(X)
        return (z @ self.Wt + self.bt) * self.y_std + self.y_mean

    # ── training (multi-task + reconstruction) ────────────────────────────
    def fit(self, X, Y, *, epochs: int = 120, lr: float = 0.05,
            batch: int = 64, recon_weight: float = 0.3, seed: int = 0) -> "FoundationEncoder":
        X = np.asarray(X, dtype=float)
        Y = np.asarray(Y, dtype=float)
        self._fit_scalers(X, Y)
        Xs = self._xs(X)
        Ys = (Y - self.y_mean) / self.y_std
        rng = np.random.default_rng(seed)
        n = len(X)
        for _ in range(epochs):
            idx = rng.permutation(n)
            epoch_loss = 0.0
            for start in range(0, n, batch):
                b = idx[start:start + batch]
                xb, yb = Xs[b], Ys[b]
                m = len(b)
                # forward
                pre = xb @ self.W1 + self.b1
                z = np.tanh(pre)
                yhat = z @ self.Wt + self.bt
                xrec = z @ self.Wd + self.bd
                # losses
                e_task = yhat - yb
                e_rec = (xrec - xb) * recon_weight
                epoch_loss += float((e_task ** 2).mean() + recon_weight * ((xrec - xb) ** 2).mean())
                # backprop
                g_yhat = 2.0 * e_task / m
                g_xrec = 2.0 * e_rec / m
                gWt = z.T @ g_yhat
                gbt = g_yhat.sum(0)
                gWd = z.T @ g_xrec
                gbd = g_xrec.sum(0)
                gz = g_yhat @ self.Wt.T + g_xrec @ self.Wd.T
                gpre = gz * (1.0 - z ** 2)
                gW1 = xb.T @ gpre
                gb1 = gpre.sum(0)
                # update
                self.Wt -= lr * gWt; self.bt -= lr * gbt
                self.Wd -= lr * gWd; self.bd -= lr * gbd
                self.W1 -= lr * gW1; self.b1 -= lr * gb1
            self.history.append(round(epoch_loss / max(1, n // batch), 5))
        return self

    # ── access for adapters ───────────────────────────────────────────────
    def head_init(self) -> dict[str, Any]:
        """Pretrained per-task head (in embedding space) + target scalers,
        used to warm-start domain adapters so they predict immediately."""
        return {"Wt": self.Wt.copy(), "bt": self.bt.copy(),
                "y_mean": self.y_mean.copy(), "y_std": self.y_std.copy()}

    # ── persistence ───────────────────────────────────────────────────────
    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k).tolist() for k in
                ("W1", "b1", "Wt", "bt", "Wd", "bd", "x_mean", "x_std",
                 "y_mean", "y_std")} | {"D": self.D, "H": self.H, "T": self.T}

    @classmethod
    def from_dict(cls, d: dict) -> "FoundationEncoder":
        enc = cls(d["D"], d["H"], d["T"])
        for k in ("W1", "b1", "Wt", "bt", "Wd", "bd", "x_mean", "x_std",
                  "y_mean", "y_std"):
            setattr(enc, k, np.asarray(d[k], dtype=float))
        return enc
