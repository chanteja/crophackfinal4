"""Disease Agent — owns disease risk; uses the agrilearn knowledge graph as a tool."""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim


class DiseaseAgent(BaseAgent):
    name = "disease"
    domain = "disease"
    authority = {"disease_risk": 0.95, "irrigation": 0.25}

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        prob = float(ctx.sig("disease_prob", 0.0) or 0.0)
        severity = float(ctx.sig("disease_severity", 0.0) or 0.0)
        humidity = float(ctx.sig("humidity_pct", 60.0) or 60.0)
        top = ctx.sig("disease_top", None)
        risk = min(0.98, max(prob, severity) * (1.0 + 0.4 * max(0.0, (humidity - 70) / 30)))

        # tool: knowledge graph — likely susceptible disease for this crop
        likely = top
        kg = self.tools.get("kg")
        if kg is not None and not likely:
            try:
                rows = kg.susceptible_diseases(ctx.crop)
                likely = rows[0][0] if rows else None
            except Exception:
                likely = None

        action = "spray" if risk >= 0.5 else ("monitor" if risk >= 0.2 else "none")
        claims = [Claim("disease_risk", action, confidence=round(0.5 + 0.5 * risk, 3),
                        rationale=f"risk={risk:.2f} (p={prob:.2f}, sev={severity:.2f}, "
                                  f"humidity={humidity:.0f}%)",
                        data={"risk": round(risk, 3), "likely_disease": likely})]
        # over-wet fields spread foliar disease → nudge toward lighter irrigation
        if risk >= 0.6 and ctx.irrigation_method in ("Flood", "Furrow"):
            claims.append(Claim("irrigation", "irrigate_half", confidence=0.45,
                                rationale="high disease risk — avoid over-wetting canopy"))
        return AgentProposal(agent=self.name, domain=self.domain, claims=claims,
                             confidence=claims[0].confidence,
                             explanation={"risk": round(risk, 3), "likely_disease": likely,
                                          "action": action})
