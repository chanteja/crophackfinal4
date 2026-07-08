"""Market Agent — owns sell/hold timing from mandi price + crop stage."""
from __future__ import annotations

from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim


class MarketAgent(BaseAgent):
    name = "market"
    domain = "market"
    authority = {"sell_timing": 0.95}

    # rough "good price" floors (₹/quintal) — replaced by learned MSP/market later
    GOOD_PRICE = {"Rice": 2200.0, "Wheat": 2100.0, "Cotton": 6500.0}

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        price = ctx.sig("market_price", None)
        if price is None:
            return AgentProposal(agent=self.name, domain=self.domain, confidence=0.2,
                                 claims=[Claim("sell_timing", "hold", 0.2,
                                               "no live price signal")],
                                 explanation={"note": "no price"})
        price = float(price)
        floor = self.GOOD_PRICE.get(ctx.crop, price * 0.95)
        near_harvest = ctx.growth_stage == "late"
        if near_harvest and price >= floor:
            stance, conf, why = "sell", 0.8, f"price ₹{price:.0f} ≥ floor ₹{floor:.0f} near harvest"
        elif price >= floor * 1.1:
            stance, conf, why = "sell", 0.6, f"price ₹{price:.0f} unusually high"
        else:
            stance, conf, why = "hold", 0.65, f"price ₹{price:.0f} below floor ₹{floor:.0f}"
        return AgentProposal(agent=self.name, domain=self.domain,
                             claims=[Claim("sell_timing", stance, conf, why,
                                           data={"price": price, "floor": floor})],
                             confidence=conf, explanation={"price": price, "floor": floor})
