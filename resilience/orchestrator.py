"""
resilience/orchestrator.py — the Decision Orchestrator (always answers).

Composes multiple resilient recommendation sources — the multi-agent society, the
causal engine, the V20 optimiser, the foundation model — in priority order, each
already internally fault-tolerant, and ends with a guaranteed static agronomic
default that CANNOT fail. It returns the best available recommendation and a
degradation report. Even if every intelligent subsystem is down, the farmer still
gets a safe, useful answer. No subsystem is a single point of failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from resilience.contracts import EngineEnvelope, FallbackStatus, HealthStatus
from resilience.fallback import FallbackChain
from resilience.resilient_engine import ResilientEngine


@dataclass
class OrchestratedDecision:
    recommendation: Any
    source: str
    confidence: float
    resilience_level: str                  # full | degraded | minimal | offline
    health_status: str
    degraded: bool
    usable: bool
    sources_report: list[dict] = field(default_factory=list)
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__


def _level(env: EngineEnvelope) -> str:
    if env.health_status == HealthStatus.OFFLINE:
        return "offline"
    return {FallbackStatus.PRIMARY: "full",
            FallbackStatus.FALLBACK: "degraded",
            FallbackStatus.BACKUP: "degraded",
            FallbackStatus.CACHED: "minimal",
            FallbackStatus.STATIC: "minimal",
            FallbackStatus.NONE: "none"}.get(env.fallback_status, "degraded")


class DecisionOrchestrator:
    def __init__(self, sources: list[ResilientEngine], *,
                 min_confidence: float = 0.5) -> None:
        self.sources = sources
        self.min_confidence = min_confidence

    def decide(self, context: dict[str, Any], *, key: str = "") -> OrchestratedDecision:
        key = key or context.get("farm_id") or context.get("district") or "default"
        envs: list[EngineEnvelope] = []
        chosen: Optional[EngineEnvelope] = None
        for src in self.sources:
            env = src.call(key, context)
            envs.append(env)
            # fast path: a fresh, confident, non-degraded answer wins immediately
            if (chosen is None and env.usable and not env.degraded
                    and env.confidence >= self.min_confidence
                    and env.fallback_status == FallbackStatus.PRIMARY):
                chosen = env
                break
        if chosen is None:
            usable = [e for e in envs if e.usable]
            chosen = max(usable, key=lambda e: e.confidence) if usable else None

        report = [{"engine": e.engine, "source": e.source,
                   "fallback_status": e.fallback_status.value,
                   "health": e.health_status.value, "confidence": e.confidence,
                   "usable": e.usable} for e in envs]

        if chosen is None:                       # only if NO static default exists
            return OrchestratedDecision(
                recommendation={"action": "no_irrigation",
                                "note": "all systems unavailable — apply local knowledge"},
                source="last_resort", confidence=0.2, resilience_level="none",
                health_status="unhealthy", degraded=True, usable=True,
                sources_report=report,
                explanation="Every subsystem failed; returned a conservative default.")

        level = _level(chosen)
        degraded = level != "full"
        expl = (f"Served by '{chosen.source}' ({chosen.fallback_status.value}). "
                + ("All primary intelligence healthy." if not degraded else
                   f"Degraded to {level}: higher-priority sources unavailable — "
                   f"still returning a useful recommendation."))
        return OrchestratedDecision(
            recommendation=chosen.result, source=chosen.source,
            confidence=chosen.confidence, resilience_level=level,
            health_status=chosen.health_status.value, degraded=degraded,
            usable=True, sources_report=report, explanation=expl)


# ── the guaranteed static default (cannot fail) ──────────────────────────────

def safe_agronomic_default(context: dict[str, Any]) -> dict[str, Any]:
    """Rule-based irrigation advice from whatever context we have. Never fails."""
    moisture = context.get("soil_moisture", context.get("soil_moisture_pct"))
    stage = context.get("stage", context.get("growth_stage", "mid"))
    threshold = {"early": 55, "mid": 60, "late": 45}.get(stage, 55)
    if moisture is None:
        action = "irrigate_light_if_dry"
        note = "No live data — apply light irrigation only if topsoil is visibly dry."
    elif moisture < threshold:
        action, note = "irrigate_today", "Soil below stage threshold — irrigate."
    else:
        action, note = "no_irrigation", "Soil adequate — hold irrigation."
    return {"action": action, "confidence": 0.4, "note": note,
            "advisory": "Static agronomic safety net (offline-capable)."}


def build_static_source() -> ResilientEngine:
    chain = FallbackChain("static_default", version="rules-1.0").static(
        "safe_agronomic_default", safe_agronomic_default)
    return ResilientEngine(chain)
