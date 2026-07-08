"""Government Scheme Agent — matches the farmer to eligible subsidy schemes."""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim
from agents.specialists.knowledge_base import eligible_schemes


class SchemeAgent(BaseAgent):
    name = "scheme"
    domain = "government_scheme"
    authority = {"scheme": 1.0}

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        schemes = eligible_schemes(ctx)
        names = [s["scheme"] for s in schemes]
        conf = round(min(0.9, 0.4 + 0.1 * len(schemes)), 3)
        return AgentProposal(
            agent=self.name, domain=self.domain,
            claims=[Claim("scheme", names, conf,
                          f"{len(schemes)} eligible scheme(s)", data={"schemes": schemes})],
            confidence=conf, explanation={"eligible": schemes})
