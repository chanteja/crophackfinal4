"""Water Agent — the former centralised optimiser, now one voice among nine."""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim
from agents.specialists._agronomy import TARGET, THRESHOLD


class WaterAgent(BaseAgent):
    name = "water"
    domain = "water"
    authority = {"irrigation": 0.9}

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        stage = ctx.growth_stage
        moisture = float(ctx.sig("soil_moisture", 55.0) or 55.0)
        target, thr = TARGET[stage], THRESHOLD[stage]
        deficit = max(0.0, target - moisture)
        if moisture < thr:
            action, util, conf = "irrigate_today", min(1.0, deficit / target + 0.4), \
                round(min(0.95, 0.6 + deficit / target), 3)
            why = f"moisture {moisture:.0f}% below stress threshold {thr:.0f}%"
        elif moisture < target:
            action, util, conf = "irrigate_half", 0.5, 0.6
            why = f"moisture {moisture:.0f}% below target {target:.0f}% but above stress"
        else:
            action, util, conf = "no_irrigation", 0.7, 0.8
            why = f"moisture {moisture:.0f}% at/above target {target:.0f}%"
        claim = Claim("irrigation", action, confidence=conf, rationale=why,
                      utility=round(util, 3),
                      data={"moisture": moisture, "deficit_pct": round(deficit, 1)})
        return AgentProposal(agent=self.name, domain=self.domain, claims=[claim],
                             primary_action=action, confidence=conf,
                             explanation={"moisture": moisture, "target": target,
                                          "threshold": thr, "deficit_pct": deficit})

    def review(self, own, peers, ctx):
        """If Weather says heavy rain, the Water Agent concedes (lowers its own
        irrigation confidence) — independent agents updating on peer evidence."""
        objs = []
        for p in peers:
            rc = p.claim_on("rain_forecast")
            if rc and rc.stance == "heavy" and own.primary_action == "irrigate_today":
                c = own.claim_on("irrigation")
                if c:
                    c.confidence = round(c.confidence * 0.5, 3)
                    own.confidence = c.confidence
                objs.append({"about": p.agent, "topic": "irrigation",
                             "note": "conceded: rain forecast reduces irrigation need"})
        return objs
