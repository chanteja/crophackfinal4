"""Knowledge Agent — stage-appropriate agronomy from the KB + knowledge graph."""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim
from agents.specialists.knowledge_base import agronomy_tips


class KnowledgeAgent(BaseAgent):
    name = "knowledge"
    domain = "agronomy"
    authority = {"agronomy": 0.9, "disease_risk": 0.4}

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        tips = agronomy_tips(ctx.crop, ctx.growth_stage)
        kg = self.tools.get("kg")
        if kg is not None:
            try:
                rows = kg.susceptible_diseases(ctx.crop)
                if rows:
                    tips = tips + [f"Scout for {rows[0][0]} (top susceptibility this crop)."]
            except Exception:
                pass
        return AgentProposal(
            agent=self.name, domain=self.domain,
            claims=[Claim("agronomy", tips, 0.7,
                          f"{ctx.growth_stage}-stage guidance for {ctx.crop}",
                          data={"tips": tips})],
            confidence=0.7, explanation={"tips": tips})
