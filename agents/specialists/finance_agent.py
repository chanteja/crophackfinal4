"""Finance Agent — owns the budget; can veto an action the farmer cannot afford."""
from __future__ import annotations

from intelligence import physics
from agents.core.base import BaseAgent
from agents.core.contracts import AgentContext, AgentProposal, Claim
from agents.specialists._agronomy import TARGET

WATER_COST_PER_KL_INR = 3.0


class FinanceAgent(BaseAgent):
    name = "finance"
    domain = "finance"
    authority = {"budget": 0.95, "irrigation": 0.5}

    def _estimate_irrigation_cost(self, ctx: AgentContext) -> float:
        stage = ctx.growth_stage
        moisture = float(ctx.sig("soil_moisture", 55.0) or 55.0)
        deficit_mm = max(0.0, (TARGET[stage] - moisture) / 100.0 *
                         physics.AWC_MM_PER_M.get(ctx.soil_type, 170.0) *
                         physics.ROOT_DEPTH_M.get(stage, 0.5))
        litres = deficit_mm / max(0.5, physics.INFILTRATION_EFF.get(ctx.soil_type, 0.8)) \
            * physics.LITRES_PER_MM_PER_ACRE * max(ctx.land_acres, 0.1)
        return round(litres / 1000.0 * WATER_COST_PER_KL_INR, 2)

    def _reason(self, ctx: AgentContext) -> AgentProposal:
        cost = self._estimate_irrigation_cost(ctx)
        budget = ctx.budget_inr
        claims = []
        if budget is None:
            claims.append(Claim("budget", "unknown", 0.3, "no budget provided",
                                data={"est_irrigation_cost_inr": cost}))
            conf = 0.3
        elif cost > budget:
            claims.append(Claim("budget", "over", 0.8,
                                f"irrigation ≈₹{cost:.0f} exceeds budget ₹{budget:.0f}",
                                data={"est_cost": cost, "budget": budget}))
            # affordability HARD veto: full dose is infeasible; if even half is
            # unaffordable, forbid that too. This is a feasibility constraint, not
            # a preference — arbitration removes vetoed stances from contention.
            if budget >= cost * 0.5:
                stance, veto = "irrigate_half", ["irrigate_today"]
            else:
                stance, veto = "no_irrigation", ["irrigate_today", "irrigate_half"]
            claims.append(Claim("irrigation", stance, 0.7,
                                "capped to what the farmer can afford", veto=veto))
            conf = 0.8
        else:
            claims.append(Claim("budget", "ok", 0.7,
                                f"irrigation ≈₹{cost:.0f} within budget ₹{budget:.0f}",
                                data={"est_cost": cost, "budget": budget}))
            conf = 0.6
        return AgentProposal(agent=self.name, domain=self.domain, claims=claims,
                             confidence=conf,
                             explanation={"est_irrigation_cost_inr": cost,
                                          "budget_inr": budget})
