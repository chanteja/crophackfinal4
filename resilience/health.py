"""
resilience/health.py — per-engine health scoring.

An EWMA of success rate discounted by recent latency, plus a consecutive-failure
counter, produces a health score ∈ [0,1] and a status. Scores drive fleet
dashboards, failover priority, and the orchestrator's engine ordering — an
unhealthy engine is de-prioritised before it can hurt a farmer.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from resilience.contracts import HealthStatus


@dataclass
class HealthSnapshot:
    score: float
    status: HealthStatus
    n_calls: int
    error_rate: float
    avg_latency_ms: float
    consecutive_failures: int


class HealthMonitor:
    def __init__(self, alpha: float = 0.3, latency_budget_ms: float = 1000.0) -> None:
        self.alpha = alpha
        self.latency_budget = latency_budget_ms
        self._succ = 1.0
        self._lat = 0.0
        self._n = 0
        self._errors = 0
        self._consec = 0

    def record(self, *, ok: bool, latency_ms: float) -> None:
        self._n += 1
        if ok:
            self._consec = 0
        else:
            self._errors += 1
            self._consec += 1
        self._succ = (1 - self.alpha) * self._succ + self.alpha * (1.0 if ok else 0.0)
        self._lat = (1 - self.alpha) * self._lat + self.alpha * latency_ms

    @property
    def consecutive_failures(self) -> int:
        return self._consec

    @property
    def score(self) -> float:
        penalty = min(0.3, self._lat / max(self.latency_budget, 1.0) * 0.3)
        return round(max(0.0, min(1.0, self._succ - penalty)), 4)

    def status(self) -> HealthStatus:
        s = self.score
        if self._consec >= 3:
            return HealthStatus.UNHEALTHY
        return (HealthStatus.HEALTHY if s >= 0.75 else
                HealthStatus.DEGRADED if s >= 0.4 else HealthStatus.UNHEALTHY)

    def snapshot(self) -> HealthSnapshot:
        return HealthSnapshot(
            score=self.score, status=self.status(), n_calls=self._n,
            error_rate=round(self._errors / self._n, 4) if self._n else 0.0,
            avg_latency_ms=round(self._lat, 2), consecutive_failures=self._consec)
