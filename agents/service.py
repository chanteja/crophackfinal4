"""
agents/service.py — MultiAgentSystem composition root.

Wires the registry (all nine agents, sharing a memory store + tools), the bus,
and the collaboration layers into one object. Provides context builders from a
V20 ``FarmState`` or a V23 live ``TwinState`` so the society plugs into the rest
of the platform, and a ``learn`` hook that fans outcomes back into every agent's
private memory.
"""

from __future__ import annotations

from typing import Any, Optional

from agents.bus import AgentBus
from agents.consensus import ConsensusEngine, FinalRecommendation
from agents.core.contracts import AgentContext
from agents.negotiation import NegotiationLayer
from agents.orchestrator import MultiAgentOrchestrator
from agents.registry import AgentRegistry
from agents.specialists import ALL_AGENTS


class MultiAgentSystem:
    def __init__(self, *, tools: Optional[dict] = None,
                 memory_store: Optional[dict] = None,
                 negotiation_rounds: int = 1) -> None:
        self.memory_store: dict = memory_store if memory_store is not None else {}
        self.tools = tools or self._default_tools()
        self.bus = AgentBus()
        self.registry = AgentRegistry()
        for cls in ALL_AGENTS:
            self.registry.register(cls(memory_store=self.memory_store, tools=self.tools))
        self.orchestrator = MultiAgentOrchestrator(
            self.registry, bus=self.bus,
            negotiation=NegotiationLayer(bus=self.bus, rounds=negotiation_rounds),
            consensus=ConsensusEngine())

    @staticmethod
    def _default_tools() -> dict:
        tools: dict[str, Any] = {}
        try:  # reuse the learning platform's knowledge graph as an agent tool
            from agrilearn.api.deps import get_platform
            tools["kg"] = get_platform().kg
        except Exception:
            tools["kg"] = None
        return tools

    # ── the collaborative decision ────────────────────────────────────────
    def decide(self, ctx: AgentContext) -> FinalRecommendation:
        self.bus.clear_transcript()
        return self.orchestrator.run(ctx)

    def learn(self, farm_id: str, outcome: dict[str, Any]) -> None:
        for agent in self.registry.all():
            agent.learn(farm_id, outcome)

    def health(self) -> dict[str, Any]:
        return self.registry.health()

    # ── context builders ──────────────────────────────────────────────────
    @staticmethod
    def context_from_farm_state(fs, *, budget_inr: Optional[float] = None,
                                signals_extra: Optional[dict] = None) -> AgentContext:
        def v(est):
            return est.value if est is not None else None
        signals = {
            "soil_moisture": v(fs.soil_moisture),
            "crop_stress": v(fs.crop_stress),
            "expected_yield_frac": v(fs.expected_yield_frac),
            "yield_sigma": (fs.expected_yield_frac.sigma
                            if fs.expected_yield_frac else 0.1),
            "temp_c": v(fs.temp_c),
            "rain_prob_pct": v(fs.rain_prob_pct),
            "forecast_rain_mm": v(fs.forecast_rain_mm),
            "disease_prob": (fs.disease.top[1] if fs.disease.probs else 0.0),
            "disease_top": (fs.disease.top[0] if fs.disease.probs else None),
        }
        signals.update(signals_extra or {})
        return AgentContext(
            farm_id=fs.farm_id, crop=fs.crop, soil_type=fs.soil_type,
            irrigation_method=fs.irrigation_method, land_acres=fs.land_acres,
            district=fs.district, days_since_planting=fs.days_since_planting,
            lat=fs.lat, lng=fs.lng, growth_stage=fs.growth_stage,
            signals={k: val for k, val in signals.items() if val is not None},
            budget_inr=budget_inr)

    @staticmethod
    def context_from_twin(twin_state, *, budget_inr: Optional[float] = None) -> AgentContext:
        s = twin_state
        signals = {
            "soil_moisture": s.get("soil_moisture_pct"),
            "crop_stress": s.get("crop_stress"),
            "expected_yield_frac": s.get("expected_yield_frac"),
            "temp_c": s.get("temp_c"),
            "rain_prob_pct": s.get("rain_prob_pct"),
            "forecast_rain_mm": s.get("forecast_rain_mm"),
            "humidity_pct": s.get("humidity_pct"),
            "disease_severity": s.get("disease_severity"),
            "disease_prob": (max(s.disease_probs.values()) if s.disease_probs else 0.0),
            "disease_top": (max(s.disease_probs, key=s.disease_probs.get)
                            if s.disease_probs else None),
            "market_price": s.get("market_price"),
        }
        return AgentContext(
            farm_id=s.farm_id, crop=s.crop, soil_type=s.soil_type,
            irrigation_method=s.irrigation_method, land_acres=s.land_acres,
            district=s.district, days_since_planting=s.days_since_planting(),
            lat=s.lat, lng=s.lng, growth_stage=s.growth_stage,
            signals={k: val for k, val in signals.items() if val is not None},
            budget_inr=budget_inr)
