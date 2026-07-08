"""
agrilearn/drift/model_drift.py — concept drift via Page-Hinkley + perf window.

Feature drift asks "has the input changed?"; model drift asks "has the model
gotten worse?". We watch the stream of per-decision *errors* (1 − reward, or
Brier) with the Page-Hinkley test — an online change detector that flags a
sustained increase in mean error without storing the whole history. A rolling
performance window gives a human-readable "recent vs baseline" comparison.

Page-Hinkley cumulative statistic:
    m_t = Σ (x_i − x̄_i − δ),   PH_t = m_t − min_{i≤t} m_i
flag drift when PH_t > λ. State serialises to a repo blob.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class ModelDriftState:
    n: int = 0
    mean: float = 0.0
    cum: float = 0.0
    min_cum: float = 0.0


class ModelDriftDetector:
    def __init__(self, delta: float = 0.005, lam: float = 0.5,
                 window: int = 50, state: Optional[dict] = None,
                 recent: Optional[list[float]] = None) -> None:
        self.delta = delta
        self.lam = lam
        self.window = window
        s = state or {}
        self.n = s.get("n", 0)
        self.mean = s.get("mean", 0.0)
        self.cum = s.get("cum", 0.0)
        self.min_cum = s.get("min_cum", 0.0)
        self.recent: deque[float] = deque(recent or [], maxlen=window)

    def update(self, error: float) -> bool:
        """Feed one error signal (higher = worse). Returns True if drift flagged."""
        self.n += 1
        self.mean += (error - self.mean) / self.n
        self.cum += error - self.mean - self.delta
        self.min_cum = min(self.min_cum, self.cum)
        self.recent.append(error)
        return (self.cum - self.min_cum) > self.lam

    @property
    def ph_stat(self) -> float:
        return round(self.cum - self.min_cum, 4)

    def recent_mean(self) -> Optional[float]:
        return round(sum(self.recent) / len(self.recent), 4) if self.recent else None

    def reset(self) -> None:
        """Call after a retrain/promotion so detection restarts from the new baseline."""
        self.n = 0
        self.mean = 0.0
        self.cum = 0.0
        self.min_cum = 0.0
        self.recent.clear()

    def to_dict(self) -> dict[str, Any]:
        return {"n": self.n, "mean": self.mean, "cum": self.cum,
                "min_cum": self.min_cum, "recent": list(self.recent),
                "delta": self.delta, "lam": self.lam, "window": self.window}

    @classmethod
    def from_dict(cls, d: Optional[dict]) -> "ModelDriftDetector":
        if not d:
            return cls()
        return cls(delta=d.get("delta", 0.005), lam=d.get("lam", 0.5),
                   window=d.get("window", 50), state=d, recent=d.get("recent"))
