"""
enterprise/observability/observability.py — metrics, health, structured logs.

A lightweight, dependency-free metrics registry (counters, gauges, histograms)
with a Prometheus text-exposition export, plus health/readiness aggregation and
structured (JSON) log emission. Complements the existing Prometheus stack; the
gateway feeds request metrics here so every enterprise concern is observable.
"""

from __future__ import annotations

import json
import time
from typing import Any, Optional


class Observability:
    def __init__(self) -> None:
        self._counters: dict[str, float] = {}
        self._gauges: dict[str, float] = {}
        self._hist: dict[str, list[float]] = {}
        self._health: dict[str, bool] = {}
        self._started = time.time()

    # ── metrics ───────────────────────────────────────────────────────────
    @staticmethod
    def _key(name: str, labels: Optional[dict]) -> str:
        if not labels:
            return name
        lab = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
        return f"{name}{{{lab}}}"

    def incr(self, name: str, by: float = 1.0, labels: Optional[dict] = None) -> None:
        self._counters[self._key(name, labels)] = \
            self._counters.get(self._key(name, labels), 0.0) + by

    def gauge(self, name: str, value: float, labels: Optional[dict] = None) -> None:
        self._gauges[self._key(name, labels)] = value

    def observe(self, name: str, value: float) -> None:
        self._hist.setdefault(name, []).append(value)

    # ── health ────────────────────────────────────────────────────────────
    def set_health(self, component: str, ok: bool) -> None:
        self._health[component] = ok

    def health(self) -> dict[str, Any]:
        healthy = all(self._health.values()) if self._health else True
        return {"status": "healthy" if healthy else "degraded",
                "uptime_s": round(time.time() - self._started, 1),
                "components": dict(self._health)}

    # ── exports ───────────────────────────────────────────────────────────
    def histogram_summary(self, name: str) -> dict[str, float]:
        vals = sorted(self._hist.get(name, []))
        if not vals:
            return {}
        def p(q): return vals[min(len(vals) - 1, int(q * len(vals)))]
        return {"count": len(vals), "p50": round(p(0.5), 2),
                "p95": round(p(0.95), 2), "p99": round(p(0.99), 2),
                "max": round(vals[-1], 2)}

    def prometheus(self) -> str:
        lines = []
        for k, v in sorted(self._counters.items()):
            lines.append(f"{k} {v}")
        for k, v in sorted(self._gauges.items()):
            lines.append(f"{k} {v}")
        for name in sorted(self._hist):
            s = self.histogram_summary(name)
            for q in ("p50", "p95", "p99"):
                lines.append(f'{name}{{quantile="{q}"}} {s[q]}')
            lines.append(f"{name}_count {s['count']}")
        return "\n".join(lines)

    def log(self, level: str, event: str, **fields) -> str:
        rec = {"ts": round(time.time(), 3), "level": level, "event": event, **fields}
        return json.dumps(rec)
