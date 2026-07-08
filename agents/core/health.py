"""
agents/core/health.py — per-agent health (a lightweight circuit signal).

Every agent call is timed and its success/failure recorded. Health is an EWMA of
success rate discounted by recent latency, exposed as a score ∈ [0,1] and a
status. Downstream, arbitration and consensus *down-weight* an unhealthy agent's
claims — a flapping Market API or a throwing Disease model quietly loses
influence instead of corrupting the recommendation.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Health:
    score: float
    status: str          # "healthy" | "degraded" | "unhealthy"
    n_calls: int
    error_rate: float
    avg_latency_ms: float


class HealthMonitor:
    def __init__(self, alpha: float = 0.3) -> None:
        self.alpha = alpha
        self._succ_ewma = 1.0
        self._lat_ewma = 0.0
        self._n = 0
        self._errors = 0

    def record(self, *, ok: bool, latency_ms: float) -> None:
        self._n += 1
        if not ok:
            self._errors += 1
        self._succ_ewma = (1 - self.alpha) * self._succ_ewma + self.alpha * (1.0 if ok else 0.0)
        self._lat_ewma = (1 - self.alpha) * self._lat_ewma + self.alpha * latency_ms

    @property
    def score(self) -> float:
        # success EWMA, lightly penalised for high latency (>250ms starts to bite)
        lat_pen = min(0.25, self._lat_ewma / 1000.0)
        return round(max(0.0, min(1.0, self._succ_ewma - lat_pen)), 4)

    def snapshot(self) -> Health:
        s = self.score
        status = "healthy" if s >= 0.75 else ("degraded" if s >= 0.4 else "unhealthy")
        return Health(score=s, status=status, n_calls=self._n,
                      error_rate=round(self._errors / self._n, 4) if self._n else 0.0,
                      avg_latency_ms=round(self._lat_ewma, 2))
