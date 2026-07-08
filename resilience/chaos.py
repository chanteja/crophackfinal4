"""
resilience/chaos.py — chaos engineering (fault injection + verification).

"Assume every service can fail at any time" is only credible if you PROVE it.
This injects faults — errors, timeouts, latency, full outages — into providers
with a configurable probability, runs named chaos scenarios, and verifies the
platform still returns a usable recommendation under each. Turns resilience from a
claim into a test.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class Fault:
    kind: str                              # error | timeout | latency | outage
    probability: float = 1.0
    latency_s: float = 3.0


def inject(fn: Callable, fault: Fault, *, rng: Optional[random.Random] = None) -> Callable:
    rng = rng or random

    def wrapped(*args, **kwargs):
        if rng.random() < fault.probability:
            if fault.kind in ("error", "outage"):
                raise ConnectionError(f"chaos:{fault.kind}")
            if fault.kind in ("timeout", "latency"):
                time.sleep(fault.latency_s)
        return fn(*args, **kwargs)
    wrapped.__chaos__ = fault      # type: ignore
    return wrapped


@dataclass
class Scenario:
    name: str
    targets: list[str]                     # provider names to break
    fault: Fault
    description: str = ""


@dataclass
class ChaosResult:
    scenario: str
    survived: bool
    recommendation_returned: bool
    resilience_level: str
    source: str
    detail: str = ""


class ChaosMonkey:
    def __init__(self, engines: list, *, rng: Optional[random.Random] = None) -> None:
        self.engines = engines             # ResilientEngine list
        self.rng = rng or random.Random(0)
        self._originals: dict[tuple, Callable] = {}

    def _apply(self, targets: list[str], fault: Fault) -> None:
        for eng in self.engines:
            for prov in eng.chain.providers:
                if prov.name in targets:
                    self._originals[(id(eng), prov.name)] = prov.fn
                    prov.fn = inject(prov.fn, fault, rng=self.rng)

    def _restore(self) -> None:
        for eng in self.engines:
            for prov in eng.chain.providers:
                orig = self._originals.get((id(eng), prov.name))
                if orig is not None:
                    prov.fn = orig
        self._originals.clear()

    def run(self, orchestrator, scenario: Scenario, context: dict) -> ChaosResult:
        self._apply(scenario.targets, scenario.fault)
        try:
            d = orchestrator.decide(context, key=f"chaos:{scenario.name}")
            return ChaosResult(
                scenario=scenario.name, survived=d.usable,
                recommendation_returned=d.recommendation is not None,
                resilience_level=d.resilience_level, source=d.source,
                detail=d.explanation)
        finally:
            self._restore()

    def run_suite(self, orchestrator, scenarios: list[Scenario],
                  context: dict) -> dict[str, Any]:
        results = [self.run(orchestrator, s, context) for s in scenarios]
        return {"total": len(results),
                "survived": sum(r.survived for r in results),
                "results": [r.__dict__ for r in results],
                "all_survived": all(r.survived for r in results)}


def default_scenarios() -> list[Scenario]:
    return [
        Scenario("primary_error", ["multi_agent"], Fault("error"),
                 "Top intelligence source throws"),
        Scenario("primary_timeout", ["multi_agent"], Fault("timeout", latency_s=5),
                 "Top source hangs past deadline"),
        Scenario("two_sources_down", ["multi_agent", "causal"], Fault("outage"),
                 "Two sources fully out"),
        Scenario("total_intelligence_outage",
                 ["multi_agent", "causal", "optimizer"], Fault("outage"),
                 "All intelligent subsystems down — only the static net remains"),
        Scenario("flaky_everything",
                 ["multi_agent", "causal", "optimizer"], Fault("error", probability=0.5),
                 "Everything intermittently failing"),
    ]
