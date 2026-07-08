"""Weather Agent — owns the rain outlook; can veto irrigation into a downpour."""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim


class WeatherAgent(BaseAgent):
    name = "weather"
    domain = "weather"
    authority = {"rain_forecast": 0.95, "irrigation": 0.6}

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        rain_prob = float(ctx.sig("rain_prob_pct", 10.0) or 10.0)
        rain_mm = float(ctx.sig("forecast_rain_mm", 0.0) or 0.0)
        heavy = rain_prob >= 70.0 and rain_mm >= 10.0
        risk = round(min(1.0, rain_prob / 100.0 * min(1.0, rain_mm / 15.0)), 3)
        claims = [Claim("rain_forecast", "heavy" if heavy else "low",
                        confidence=round(0.6 + 0.4 * (rain_prob / 100.0), 3),
                        rationale=f"{rain_prob:.0f}% chance of {rain_mm:.0f}mm",
                        data={"rain_prob_pct": rain_prob, "forecast_rain_mm": rain_mm,
                              "rain_risk": risk})]
        # Weather only speaks on irrigation when it has a strong opinion (rain coming)
        conf = 0.0
        if heavy:
            claims.append(Claim("irrigation", "no_irrigation", confidence=0.88,
                                rationale="heavy rain imminent — irrigating now wastes water",
                                utility=0.9))
            conf = 0.88
        return AgentProposal(agent=self.name, domain=self.domain, claims=claims,
                             confidence=max(conf, claims[0].confidence),
                             explanation={"rain_prob_pct": rain_prob,
                                          "forecast_rain_mm": rain_mm, "heavy": heavy})
