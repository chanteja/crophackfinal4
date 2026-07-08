"""
twin/api/routes.py — /api/v1/twin/* endpoints (additive; no existing API changed).

Full real-time twin surface: ingest events, read the live synchronised state,
time-travel to any past instant, view the prediction timeline, replay history,
run counterfactual scenarios, and simulate futures from the live state. A
capstone ``/decision`` route runs the V20 governed decision + learning platform
directly on the live twin.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from twin.api.deps import ensure_hydrated, get_twin, persist_event
from twin.events import SourceKind, TwinEvent

router = APIRouter(prefix="/api/v1/twin", tags=["digital-twin"])


class RegisterIn(BaseModel):
    crop: Optional[str] = None
    soil_type: Optional[str] = None
    irrigation_method: Optional[str] = None
    land_acres: Optional[float] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    district: Optional[str] = None
    planting_time: Optional[float] = None


class EventIn(BaseModel):
    kind: str = Field(..., description="weather|satellite|soil_sensor|market|farmer_action|irrigation|disease")
    payload: dict[str, Any]
    valid_time: Optional[float] = None
    source_id: str = ""


class ReplayIn(BaseModel):
    valid_to: float
    known_at: Optional[float] = None


class CounterfactualIn(BaseModel):
    valid_to: float
    known_at: Optional[float] = None
    drop_kinds: list[str] = Field(default_factory=list)
    inject: list[EventIn] = Field(default_factory=list)


@router.post("/{farm_id}/register")
async def register(farm_id: str, body: RegisterIn):
    await ensure_hydrated()
    st = get_twin().register_farm(farm_id, **body.model_dump(exclude_none=True))
    return {"farm_id": farm_id, "registered": True, "version": st.version}


@router.post("/{farm_id}/event")
async def ingest_event(farm_id: str, body: EventIn):
    await ensure_hydrated()
    t = get_twin()
    ev = TwinEvent(farm_id=farm_id, kind=SourceKind(body.kind), payload=body.payload,
                   valid_time=body.valid_time or time.time(), source_id=body.source_id)
    t.ingest(ev)
    await persist_event(ev)
    return t.status(farm_id)


@router.get("/{farm_id}/state")
async def state(farm_id: str):
    await ensure_hydrated()
    return get_twin().status(farm_id)


@router.get("/{farm_id}/state/as-of")
async def state_as_of(farm_id: str, valid_to: float, known_at: Optional[float] = None):
    await ensure_hydrated()
    st = get_twin().state_as_of(farm_id, valid_to, known_at=known_at)
    return st.snapshot_dict() if st else {"farm_id": farm_id, "known": False}


@router.get("/{farm_id}/timeline")
async def timeline(farm_id: str, horizon: int = 7, assume_irrigation: bool = False):
    await ensure_hydrated()
    return {"farm_id": farm_id,
            "timeline": get_twin().timeline(farm_id, horizon_days=horizon,
                                            assume_irrigation=assume_irrigation)}


@router.get("/{farm_id}/events")
async def events(farm_id: str, valid_to: Optional[float] = None,
                 known_at: Optional[float] = None):
    await ensure_hydrated()
    rows = get_twin().store.events(farm_id, valid_to=valid_to or float("inf"),
                                   known_at=known_at)
    return {"farm_id": farm_id, "count": len(rows),
            "events": [e.to_dict() for e in rows]}


@router.post("/{farm_id}/replay")
async def replay(farm_id: str, body: ReplayIn):
    await ensure_hydrated()
    return get_twin().replay(farm_id, valid_to=body.valid_to, known_at=body.known_at)


@router.post("/{farm_id}/counterfactual")
async def counterfactual(farm_id: str, body: CounterfactualIn):
    await ensure_hydrated()
    drop = set(body.drop_kinds)
    transform = (lambda e: None if e.kind.value in drop else e) if drop else None
    inject = [TwinEvent(farm_id=farm_id, kind=SourceKind(i.kind), payload=i.payload,
                        valid_time=i.valid_time or body.valid_to, source_id=i.source_id)
              for i in body.inject]
    return get_twin().counterfactual(farm_id, valid_to=body.valid_to,
                                     inject=inject or None, transform=transform,
                                     known_at=body.known_at)


@router.post("/{farm_id}/simulate")
async def simulate(farm_id: str, n_samples: int = 300):
    await ensure_hydrated()
    return {"farm_id": farm_id,
            "futures": get_twin().simulate_future(farm_id, n_samples=n_samples)}


@router.post("/{farm_id}/decision")
async def twin_decision(farm_id: str):
    """Run the V20 governed decision + learning platform on the LIVE twin state."""
    await ensure_hydrated()
    t = get_twin()
    state = t.get_state(farm_id)
    if state is None:
        return {"farm_id": farm_id, "known": False}
    from intelligence.pipeline import decide_irrigation
    from agrilearn.api.deps import get_platform
    fs = state.to_farm_state()
    d = await decide_irrigation(fs, platform=get_platform(), n_samples=200)
    return {"farm_id": farm_id, "tier": d.tier,
            "action": d.action.key if d.action else None,
            "confidence": d.confidence, "explanation": d.explanation}
