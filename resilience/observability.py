"""
resilience/observability.py — resilience-specific observability.

Aggregates every engine's health, circuit state, fallback rate and latency into a
single fleet view, and exports Prometheus-style metrics. This is the pane of glass
an on-call engineer watches during an incident: what's degraded, what's failing
over, what's recovering.
"""

from __future__ import annotations

from typing import Any


class ResilienceObservability:
    def __init__(self) -> None:
        self._counters: dict[str, float] = {}
        self._latency: dict[str, list[float]] = {}

    def record(self, envelope) -> None:
        e = envelope
        self._counters[f"calls_total{{engine=\"{e.engine}\"}}"] = \
            self._counters.get(f"calls_total{{engine=\"{e.engine}\"}}", 0) + 1
        self._counters[f"fallback_total{{engine=\"{e.engine}\",status=\"{e.fallback_status.value}\"}}"] = \
            self._counters.get(f"fallback_total{{engine=\"{e.engine}\",status=\"{e.fallback_status.value}\"}}", 0) + 1
        if e.degraded:
            self._counters[f"degraded_total{{engine=\"{e.engine}\"}}"] = \
                self._counters.get(f"degraded_total{{engine=\"{e.engine}\"}}", 0) + 1
        self._latency.setdefault(e.engine, []).append(e.latency_ms)

    def fleet_view(self, engines: list) -> dict[str, Any]:
        rows = []
        scores = []
        for eng in engines:
            h = eng.health()
            score = eng.health_score()
            scores.append(score)
            rows.append({"engine": h["engine"], "version": h["version"],
                         "score": score, "offline": h["offline"],
                         "providers": h["providers"]})
        overall = round(sum(scores) / len(scores), 4) if scores else 1.0
        return {"platform_health_score": overall,
                "status": "healthy" if overall >= 0.75 else
                          "degraded" if overall >= 0.4 else "critical",
                "engines": rows,
                "degraded_engines": [r["engine"] for r in rows if r["score"] < 0.75]}

    def prometheus(self) -> str:
        lines = [f"{k} {v}" for k, v in sorted(self._counters.items())]
        for eng, lats in sorted(self._latency.items()):
            s = sorted(lats)
            p95 = s[min(len(s) - 1, int(0.95 * len(s)))] if s else 0
            lines.append(f'engine_latency_ms{{engine="{eng}",quantile="p95"}} {round(p95,2)}')
        return "\n".join(lines)
