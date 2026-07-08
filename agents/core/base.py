"""
agents/core/base.py — the BaseAgent contract.

Every specialist subclasses this and implements ``_reason(context) -> AgentProposal``.
The base wraps each reasoning call with health timing, memory logging, and
fault isolation: a subclass that raises does not crash the society — it returns a
low-confidence abstention and its health score decays, so the collaboration
degrades gracefully. This is what makes the agents *independent*: one bad agent
cannot take down the recommendation.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional

from agents.core.contracts import AgentContext, AgentProposal, Claim
from agents.core.health import HealthMonitor
from agents.core.memory import AgentMemory

logger = logging.getLogger("agents.base")


class BaseAgent:
    name: str = "agent"
    domain: str = "generic"
    #: topics this agent is authoritative / contributes on → authority weight [0,1]
    authority: dict[str, float] = {}

    def __init__(self, *, memory_store: Optional[dict] = None,
                 tools: Optional[dict[str, Any]] = None) -> None:
        self.memory = AgentMemory(self.name, memory_store)
        self.health = HealthMonitor()
        self.tools = tools or {}

    # subclasses implement this
    def _reason(self, ctx: AgentContext) -> AgentProposal:  # pragma: no cover
        raise NotImplementedError

    # public entry: timed, memory-logged, fault-isolated
    def reason(self, ctx: AgentContext) -> AgentProposal:
        t0 = time.perf_counter()
        try:
            proposal = self._reason(ctx)
            ok = True
        except Exception as exc:                       # fault isolation
            logger.warning("agent %s failed: %s", self.name, exc)
            proposal = AgentProposal(agent=self.name, domain=self.domain,
                                     confidence=0.0,
                                     explanation={"error": str(exc), "abstained": True})
            ok = False
        latency_ms = (time.perf_counter() - t0) * 1000.0
        self.health.record(ok=ok, latency_ms=latency_ms)
        proposal.health = self.health.score
        self.memory.remember(f"proposals:{ctx.farm_id}",
                             {"conf": proposal.confidence,
                              "action": proposal.primary_action,
                              "ok": ok})
        return proposal

    # optional negotiation hook (default: no objections). Subclasses override to
    # critique peers and (optionally) revise their OWN proposal in place.
    def review(self, own: AgentProposal, peers: list[AgentProposal],
               ctx: AgentContext) -> list[dict[str, Any]]:
        return []

    # outcome feedback (closes the loop into agent memory)
    def learn(self, ctx_farm_id: str, outcome: dict[str, Any]) -> None:
        self.memory.remember(f"outcomes:{ctx_farm_id}", outcome)

    def authority_on(self, topic: str) -> float:
        return self.authority.get(topic, 0.0)

    def health_snapshot(self):
        return self.health.snapshot()
