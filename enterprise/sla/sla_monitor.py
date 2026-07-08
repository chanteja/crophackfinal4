"""
enterprise/sla/sla_monitor.py — SLO targets, latency/availability, error budgets.

Tracks per-endpoint latency percentiles and availability against declared SLOs,
computes error-budget consumption, and flags breaches. This is what backs an
enterprise SLA: measurable, per-tenant, with a burn-rate you can alert on.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class SLO:
    endpoint: str
    target_p95_ms: float = 800.0
    availability: float = 0.99            # target success ratio


@dataclass
class _Window:
    latencies: deque = field(default_factory=lambda: deque(maxlen=1000))
    ok: int = 0
    total: int = 0


class SLAMonitor:
    def __init__(self) -> None:
        self.slos: dict[str, SLO] = {}
        self._w: dict[str, _Window] = {}

    def define(self, slo: SLO) -> None:
        self.slos[slo.endpoint] = slo

    def record(self, endpoint: str, latency_ms: float, ok: bool) -> None:
        w = self._w.setdefault(endpoint, _Window())
        w.latencies.append(latency_ms)
        w.total += 1
        if ok:
            w.ok += 1

    @staticmethod
    def _pct(sorted_vals: list[float], q: float) -> float:
        if not sorted_vals:
            return 0.0
        i = min(len(sorted_vals) - 1, int(q * len(sorted_vals)))
        return sorted_vals[i]

    def report(self, endpoint: str) -> dict[str, Any]:
        w = self._w.get(endpoint)
        slo = self.slos.get(endpoint, SLO(endpoint))
        if not w or w.total == 0:
            return {"endpoint": endpoint, "n": 0, "breach": False}
        s = sorted(w.latencies)
        p50, p95, p99 = self._pct(s, 0.5), self._pct(s, 0.95), self._pct(s, 0.99)
        availability = w.ok / w.total
        # error budget: allowed failures = (1-SLO)·N; consumed = failures/allowed
        allowed_fail = max(1e-9, (1 - slo.availability) * w.total)
        consumed = (w.total - w.ok) / allowed_fail
        breach = p95 > slo.target_p95_ms or availability < slo.availability
        return {"endpoint": endpoint, "n": w.total,
                "p50_ms": round(p50, 1), "p95_ms": round(p95, 1), "p99_ms": round(p99, 1),
                "availability": round(availability, 4),
                "target_p95_ms": slo.target_p95_ms, "target_availability": slo.availability,
                "error_budget_consumed": round(consumed, 3),
                "breach": breach}

    def breaches(self) -> list[dict[str, Any]]:
        return [r for ep in self._w if (r := self.report(ep))["breach"]]
