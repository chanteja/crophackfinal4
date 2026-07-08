"""
Planning Agent — the integrator. It does NOT dictate the answer (consensus does);
it proposes how to *sequence* the collaboration's outputs into a coherent action
plan and flags what still needs resolving, querying peers over the bus.
"""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim


class PlanningAgent(BaseAgent):
    name = "planning"
    domain = "planning"
    authority = {"plan": 1.0}

    # the order in which resolved topics become the farmer-facing plan
    PRIORITY = ["irrigation", "disease_risk", "agronomy", "scheme", "sell_timing"]

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        horizon = {"early": 5, "mid": 7, "late": 3}[ctx.growth_stage]
        claim = Claim("plan", self.PRIORITY, 0.75,
                      f"sequence outputs over a {horizon}-day horizon",
                      data={"priority": self.PRIORITY, "horizon_days": horizon})
        return AgentProposal(agent=self.name, domain=self.domain, claims=[claim],
                             confidence=0.75,
                             explanation={"priority": self.PRIORITY,
                                          "horizon_days": horizon})
