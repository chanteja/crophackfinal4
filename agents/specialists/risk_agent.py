"""Risk Agent — the conservative voice; aggregates downside across domains."""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim


class RiskAgent(BaseAgent):
    name = "risk"
    domain = "risk"
    authority = {"risk_level": 0.95, "irrigation": 0.4}

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        stress = float(ctx.sig("crop_stress", 0.2) or 0.2)
        disease = float(ctx.sig("disease_severity", 0.0) or 0.0)
        yield_sigma = float(ctx.sig("yield_sigma", 0.1) or 0.1)
        rain_prob = float(ctx.sig("rain_prob_pct", 10.0) or 10.0) / 100.0
        # composite risk: agronomic stress + disease + forecast/outcome uncertainty
        risk = min(0.98, 0.45 * stress + 0.3 * disease + 0.15 * yield_sigma * 5
                   + 0.10 * abs(rain_prob - 0.5) * 2)
        level = "high" if risk >= 0.55 else ("moderate" if risk >= 0.3 else "low")
        claims = [Claim("risk_level", level, round(0.5 + 0.5 * risk, 3),
                        f"composite risk {risk:.2f}", data={"risk": round(risk, 3)})]
        # under high uncertainty prefer a hedged (partial) irrigation
        if risk >= 0.6:
            claims.append(Claim("irrigation", "irrigate_half", 0.5,
                                "hedge under high uncertainty (avoid over-commit)"))
        return AgentProposal(agent=self.name, domain=self.domain, claims=claims,
                             confidence=claims[0].confidence,
                             explanation={"risk": round(risk, 3), "level": level})
