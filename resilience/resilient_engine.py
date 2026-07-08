"""
resilience/resilient_engine.py — wrap ANY subsystem into a fault-tolerant engine.

This is the per-subsystem guarantee. Given a fallback chain (primary → fallbacks
→ backups → static) it walks providers in order, each protected by retries, a
timeout, a circuit breaker, health scoring, and offline gating, and falls back to
the cache's last-known-good if every provider is unavailable. It ALWAYS returns an
``EngineEnvelope`` exposing HealthStatus, Confidence, Latency, Version,
FallbackStatus and RecoveryStatus — it never raises to the caller.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from resilience.cache import CacheHierarchy
from resilience.circuit_breaker import CircuitBreaker, CircuitState
from resilience.contracts import (EngineEnvelope, FallbackStatus, HealthStatus,
                                  RecoveryStatus)
from resilience.fallback import FallbackChain, Provider
from resilience.health import HealthMonitor
from resilience.offline import OfflineMode
from resilience.retry import retry
from resilience.timeout import call_with_timeout


def _confidence(result: Any, scale: float, default: float = 0.7) -> float:
    base = default
    if isinstance(result, dict) and result.get("confidence") is not None:
        base = float(result["confidence"])
    return round(max(0.0, min(0.99, base * scale)), 4)


class ResilientEngine:
    def __init__(self, chain: FallbackChain, *, cache: Optional[CacheHierarchy] = None,
                 offline: Optional[OfflineMode] = None, retries: int = 1,
                 failure_threshold: int = 3, reset_timeout: float = 20.0) -> None:
        self.chain = chain
        self.cache = cache or CacheHierarchy()
        self.offline = offline or OfflineMode()
        self.retries = retries
        self._health: dict[str, HealthMonitor] = {}
        self._cb: dict[str, CircuitBreaker] = {}
        self._ft = failure_threshold
        self._rt = reset_timeout

    def _hm(self, name: str) -> HealthMonitor:
        return self._health.setdefault(name, HealthMonitor())

    def _breaker(self, name: str) -> CircuitBreaker:
        return self._cb.setdefault(name, CircuitBreaker(
            failure_threshold=self._ft, reset_timeout=self._rt))

    # ── the call: always returns an envelope ─────────────────────────────
    def call(self, cache_key: str, *args, **kwargs) -> EngineEnvelope:
        attempts = 0
        primary_recovery = self._recovery_of(self.chain.providers[0]) \
            if self.chain.providers else RecoveryStatus.STABLE
        for prov in self.chain.providers:
            if not self.offline.allows(prov.requires_network):
                continue                                    # skip network path while offline
            cb = self._breaker(prov.name)
            if not cb.allow():
                continue                                    # circuit open → skip instantly
            attempts += 1
            t0 = time.perf_counter()
            try:
                result = retry(
                    lambda: call_with_timeout(prov.fn, prov.timeout_s, *args, **kwargs),
                    retries=self.retries, base=0.0)
                latency = (time.perf_counter() - t0) * 1000.0
                self._hm(prov.name).record(ok=True, latency_ms=latency)
                cb.record_success()
                if prov.kind == FallbackStatus.PRIMARY:
                    self.cache.set(cache_key, result)       # keep last-known-good
                return self._envelope(prov, result, latency, attempts)
            except Exception as exc:                        # noqa: BLE001
                latency = (time.perf_counter() - t0) * 1000.0
                self._hm(prov.name).record(ok=False, latency_ms=latency)
                cb.record_failure()
                last_error = str(exc)
        # ── every provider unavailable → stale last-known-good ───────────
        cached = self.cache.get(cache_key, allow_stale=True)
        if cached is not None:
            hs = HealthStatus.OFFLINE if self.offline.offline else HealthStatus.DEGRADED
            return EngineEnvelope(
                engine=self.chain.engine, result=cached.value, health_status=hs,
                confidence=_confidence(cached.value, 0.5), latency_ms=0.0,
                version=self.chain.version, fallback_status=FallbackStatus.CACHED,
                recovery_status=primary_recovery, degraded=True, attempts=attempts,
                source=f"cache:{cached.tier}")
        # ── nothing at all (only if no static provider configured) ───────
        return EngineEnvelope(
            engine=self.chain.engine, result=None,
            health_status=HealthStatus.UNHEALTHY, confidence=0.0, latency_ms=0.0,
            version=self.chain.version, fallback_status=FallbackStatus.NONE,
            recovery_status=RecoveryStatus.FAILED, error="all providers failed",
            degraded=True, attempts=attempts)

    def _envelope(self, prov: Provider, result: Any, latency: float,
                  attempts: int) -> EngineEnvelope:
        if prov.kind == FallbackStatus.PRIMARY:
            hs = HealthStatus.OFFLINE if self.offline.offline else HealthStatus.HEALTHY
        elif self.offline.offline:
            hs = HealthStatus.OFFLINE
        else:
            hs = HealthStatus.DEGRADED
        return EngineEnvelope(
            engine=self.chain.engine, result=result, health_status=hs,
            confidence=_confidence(result, prov.confidence_scale),
            latency_ms=round(latency, 2), version=self.chain.version,
            fallback_status=prov.kind,
            recovery_status=self._recovery_of(self.chain.providers[0]),
            degraded=prov.kind != FallbackStatus.PRIMARY, attempts=attempts,
            source=prov.name)

    def _recovery_of(self, prov: Provider) -> RecoveryStatus:
        st = self._breaker(prov.name).state
        return {CircuitState.OPEN: RecoveryStatus.CIRCUIT_OPEN,
                CircuitState.HALF_OPEN: RecoveryStatus.RECOVERING,
                CircuitState.CLOSED: RecoveryStatus.STABLE}[st]

    # ── introspection ────────────────────────────────────────────────────
    def health(self) -> dict[str, Any]:
        return {"engine": self.chain.engine, "version": self.chain.version,
                "offline": self.offline.offline,
                "providers": {name: {**hm.snapshot().__dict__,
                                     "status": hm.snapshot().status.value,
                                     "circuit": self._breaker(name).state.value}
                              for name, hm in self._health.items()}}

    def health_score(self) -> float:
        primary = self.chain.providers[0].name if self.chain.providers else None
        return self._hm(primary).score if primary in self._health else 1.0
