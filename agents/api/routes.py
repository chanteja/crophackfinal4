"""
agents/api/routes.py — /api/v1/agents/* endpoints (additive; nothing removed).

Exposes the collaborative recommendation, the live agent health board, the
registry, and outcome feedback. A ``decide-from-twin`` route runs the society
directly on the V23 live digital twin.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from agents.api.deps import get_mas, persist_decision
from agents.core.contracts import AgentContext

router = APIRouter(prefix="/api/v1/agents", tags=["multi-agent"])


class DecideIn(BaseModel):
    farm_id: str
    crop: str = "Rice"
    soil_type: str = "Loamy"
    irrigation_method: str = "Flood"
    land_acres: float = 1.0
    district: str = "Other"
    days_since_planting: int = 45
    growth_stage: str = "mid"
    budget_inr: Optional[float] = None
    signals: dict[str, Any] = Field(default_factory=dict)


class OutcomeIn(BaseModel):
    action_followed: Optional[bool] = None
    actual_yield_frac: Optional[float] = None
    disease_occurred: Optional[bool] = None


@router.post("/decide")
async def decide(body: DecideIn):
    """Run the full agent collaboration and return the consensus recommendation."""
    mas = get_mas()
    ctx = AgentContext(**body.model_dump())
    rec = mas.decide(ctx)
    await persist_decision(body.farm_id, rec)
    return rec.to_dict()


@router.post("/{farm_id}/decide-from-twin")
async def decide_from_twin(farm_id: str, budget_inr: Optional[float] = None):
    """Build the context from the live digital twin, then run the society."""
    from twin.api.deps import ensure_hydrated, get_twin
    await ensure_hydrated()
    state = get_twin().get_state(farm_id)
    if state is None:
        return {"farm_id": farm_id, "known": False}
    mas = get_mas()
    ctx = mas.context_from_twin(state, budget_inr=budget_inr)
    rec = mas.decide(ctx)
    await persist_decision(farm_id, rec)
    return rec.to_dict()


@router.get("/health")
async def health():
    return get_mas().health()


@router.get("/registry")
async def registry():
    mas = get_mas()
    return {"agents": [{"name": a.name, "domain": a.domain,
                        "authority": a.authority} for a in mas.registry.all()],
            "topics": sorted(mas.registry.topics())}


@router.post("/{farm_id}/outcome")
async def outcome(farm_id: str, body: OutcomeIn):
    get_mas().learn(farm_id, body.model_dump(exclude_none=True))
    return {"farm_id": farm_id, "recorded": True}
