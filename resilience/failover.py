"""
resilience/failover.py — replica failover + recovery orchestration.

Two mechanisms above the single-engine fallback chain:

  • ReplicaPool — N interchangeable replicas of an engine; requests route to the
    healthiest replica, automatically failing over when one degrades (no single
    replica is a SPOF).
  • RecoveryOrchestrator — periodically probes engines whose circuit is open or
    that are offline, drives them through half-open recovery, and reports which
    have healed — closing the loop from failure to automatic recovery.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from resilience.contracts import EngineEnvelope, RecoveryStatus
from resilience.resilient_engine import ResilientEngine


class ReplicaPool:
    def __init__(self, engine_name: str, replicas: list[ResilientEngine]) -> None:
        self.engine_name = engine_name
        self.replicas = replicas

    def _order(self) -> list[ResilientEngine]:
        return sorted(self.replicas, key=lambda r: r.health_score(), reverse=True)

    def call(self, cache_key: str, *args, **kwargs) -> EngineEnvelope:
        best: Optional[EngineEnvelope] = None
        for rep in self._order():                         # healthiest first
            env = rep.call(cache_key, *args, **kwargs)
            if env.fallback_status.value == "primary":
                return env                                # a healthy replica answered
            best = best or env
        return best or EngineEnvelope(engine=self.engine_name)


@dataclass
class RecoveryReport:
    probed: int = 0
    recovered: list[str] = field(default_factory=list)
    still_down: list[str] = field(default_factory=list)


class RecoveryOrchestrator:
    def __init__(self) -> None:
        self._engines: dict[str, ResilientEngine] = {}

    def register(self, engine: ResilientEngine) -> None:
        self._engines[engine.chain.engine] = engine

    def run_cycle(self, cache_key: str = "__probe__", *args, **kwargs) -> RecoveryReport:
        report = RecoveryReport()
        for name, eng in self._engines.items():
            prov0 = eng.chain.providers[0] if eng.chain.providers else None
            if prov0 is None:
                continue
            rec = eng._recovery_of(prov0)
            if rec in (RecoveryStatus.CIRCUIT_OPEN, RecoveryStatus.RECOVERING):
                report.probed += 1
                env = eng.call(cache_key, *args, **kwargs)  # drives half-open probe
                if env.recovery_status == RecoveryStatus.STABLE and not env.degraded:
                    report.recovered.append(name)
                else:
                    report.still_down.append(name)
        return report
