"""
resilience/registry.py — engine registry + fleet health + recovery.

Holds every resilient engine, computes a single platform health score from their
individual scores, lists what's degraded, and drives the recovery orchestrator.
This is the control point automatic failover and recovery orchestration operate
from.
"""

from __future__ import annotations

from typing import Any, Optional

from resilience.failover import RecoveryOrchestrator
from resilience.observability import ResilienceObservability
from resilience.resilient_engine import ResilientEngine


class ResilienceRegistry:
    def __init__(self) -> None:
        self._engines: dict[str, ResilientEngine] = {}
        self.recovery = RecoveryOrchestrator()
        self.obs = ResilienceObservability()

    def register(self, engine: ResilientEngine) -> None:
        self._engines[engine.chain.engine] = engine
        self.recovery.register(engine)

    def engines(self) -> list[ResilientEngine]:
        return list(self._engines.values())

    def get(self, name: str) -> Optional[ResilientEngine]:
        return self._engines.get(name)

    def fleet_health(self) -> dict[str, Any]:
        return self.obs.fleet_view(self.engines())

    def run_recovery(self) -> dict[str, Any]:
        return self.recovery.run_cycle().__dict__
