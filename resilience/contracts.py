"""
resilience/contracts.py — the universal engine contract.

Every engine, healthy or degraded, returns the SAME ``EngineEnvelope`` exposing
HealthStatus, Confidence, Latency, Version, FallbackStatus and RecoveryStatus.
Callers (and the orchestrator) never inspect engine internals — they read the
envelope, so a failing engine degrades predictably instead of throwing.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Optional


class HealthStatus(str, Enum):
    HEALTHY = "healthy"          # primary path, nominal
    DEGRADED = "degraded"        # answering via a lesser path
    UNHEALTHY = "unhealthy"      # failing but circuit still trying
    OFFLINE = "offline"          # no network / dependencies; local-only
    RECOVERING = "recovering"    # half-open, probing


class FallbackStatus(str, Enum):
    PRIMARY = "primary"          # served by the primary engine
    FALLBACK = "fallback"        # served by a fallback engine
    BACKUP = "backup"            # served by a backup model
    CACHED = "cached"            # served from cache / last-known-good
    STATIC = "static"            # served by a safe static default
    NONE = "none"                # nothing produced (should never reach farmer)


class RecoveryStatus(str, Enum):
    STABLE = "stable"
    RECOVERING = "recovering"    # breaker half-open / retries in flight
    CIRCUIT_OPEN = "circuit_open"
    FAILED = "failed"


@dataclass
class EngineEnvelope:
    engine: str
    result: Any = None
    health_status: HealthStatus = HealthStatus.HEALTHY
    confidence: float = 0.0
    latency_ms: float = 0.0
    version: str = "unknown"
    fallback_status: FallbackStatus = FallbackStatus.PRIMARY
    recovery_status: RecoveryStatus = RecoveryStatus.STABLE
    error: Optional[str] = None
    degraded: bool = False
    attempts: int = 1
    source: str = ""             # which layer produced the result
    timestamp: float = field(default_factory=time.time)

    @property
    def ok(self) -> bool:
        return self.result is not None and self.fallback_status != FallbackStatus.NONE

    @property
    def usable(self) -> bool:
        """Anything a farmer can act on — even a cached or static answer."""
        return self.ok

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("health_status", "fallback_status", "recovery_status"):
            d[k] = getattr(self, k).value
        return d
