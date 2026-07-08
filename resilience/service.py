"""
resilience/service.py — ResilienceService composition root.

Assembles the fault-tolerant decision path: representative-but-pluggable
recommendation sources (multi-agent → causal → optimizer → guaranteed static
default), each wrapped as a ResilientEngine, orchestrated so a farmer ALWAYS gets
a recommendation. Also wires the registry (fleet health), disaster recovery,
chaos harness and observability. Real engines are plugged via ``add_source``.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from resilience.chaos import ChaosMonkey, default_scenarios, Scenario, Fault
from resilience.disaster_recovery import DisasterRecovery
from resilience.fallback import FallbackChain
from resilience.orchestrator import DecisionOrchestrator, build_static_source
from resilience.registry import ResilienceRegistry
from resilience.resilient_engine import ResilientEngine


def _heuristic(ctx: dict) -> dict:
    m = ctx.get("soil_moisture", ctx.get("soil_moisture_pct", 60))
    thr = {"early": 55, "mid": 60, "late": 45}.get(ctx.get("stage", "mid"), 55)
    action = "irrigate_today" if m < thr else "no_irrigation"
    return {"action": action, "confidence": 0.6, "by": "heuristic_fallback"}


# representative primaries (replace with real engine callables via add_source)
def _agents(ctx): return {"action": "irrigate_today", "confidence": 0.85, "by": "multi_agent"}
def _causal(ctx): return {"action": "irrigate_half", "confidence": 0.78, "by": "causal"}
def _optimizer(ctx): return {"action": "irrigate_today", "confidence": 0.80, "by": "v20_optimizer"}


class ResilienceService:
    def __init__(self) -> None:
        self.registry = ResilienceRegistry()
        self.dr = DisasterRecovery()
        self._sources: list[ResilientEngine] = []
        self._build_default()
        self.orchestrator = DecisionOrchestrator(self._sources)
        self.chaos = ChaosMonkey(self._sources)

    def _wrap(self, name: str, primary: Callable, version: str, *,
              add_static: bool = False) -> ResilientEngine:
        chain = (FallbackChain(name, version=version)
                 .primary(name, primary)
                 .fallback(f"{name}_heuristic", _heuristic, confidence_scale=0.75))
        if add_static:
            from resilience.orchestrator import safe_agronomic_default
            chain.static("safe_default", safe_agronomic_default)
        eng = ResilientEngine(chain, failure_threshold=3, retries=1)
        self.registry.register(eng)
        return eng

    def _build_default(self) -> None:
        self._sources = [
            self._wrap("multi_agent", _agents, "24.0"),
            self._wrap("causal", _causal, "25.0"),
            self._wrap("optimizer", _optimizer, "20.0"),
            build_static_source(),
        ]
        self.registry.register(self._sources[-1])

    def add_source(self, name: str, primary: Callable, version: str = "1.0",
                   *, priority: int = 0) -> None:
        """Plug a real engine callable as a resilient source (highest priority=0)."""
        eng = self._wrap(name, primary, version)
        self._sources.insert(min(priority, len(self._sources) - 1), eng)
        self.orchestrator = DecisionOrchestrator(self._sources)
        self.chaos = ChaosMonkey(self._sources)

    # ── operations ────────────────────────────────────────────────────────
    def recommend(self, context: dict[str, Any]) -> dict[str, Any]:
        d = self.orchestrator.decide(context)
        return d.to_dict()

    def fleet_health(self) -> dict[str, Any]:
        return self.registry.fleet_health()

    def run_chaos(self, context: Optional[dict] = None) -> dict[str, Any]:
        ctx = context or {"farm_id": "chaos", "soil_moisture": 38, "stage": "mid"}
        return self.chaos.run_suite(self.orchestrator, default_scenarios(), ctx)

    def run_recovery(self) -> dict[str, Any]:
        return self.registry.run_recovery()

    def dr_snapshot(self, label: str = "manual") -> dict[str, Any]:
        snap = self.dr.snapshot(lambda: {"health": self.fleet_health()}, label=label)
        return {"snapshot_id": snap.id, "created_at": snap.created_at}

    def dr_status(self) -> dict[str, Any]:
        return self.dr.status()
