"""
network/api/routes.py — /api/v1/network/* endpoints (additive; nothing removed).

Farmers contribute anonymized signals and receive regional intelligence in
return: crop intelligence, outbreak alerts, peer recommendations, and diffused
knowledge. Every response respects k-anonymity + differential privacy — no
individual farmer is ever exposed.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from network.api.deps import get_network, persist_contribution
from network.contributions import SignalType

router = APIRouter(prefix="/api/v1/network", tags=["network-intelligence"])


class ContributeIn(BaseModel):
    farmer_id: str
    lat: float
    lng: float
    crop: str
    signal_type: str = Field(..., description="disease_report|stress|yield|action_outcome|practice")
    value: Optional[float] = None
    payload: dict[str, Any] = Field(default_factory=dict)


@router.post("/contribute")
async def contribute(body: ContributeIn):
    net = get_network()
    ts = time.time()
    receipt = net.contribute(body.farmer_id, body.lat, body.lng, body.crop,
                             SignalType(body.signal_type), value=body.value,
                             payload=body.payload, ts=ts)
    await persist_contribution(receipt["cell"], body.crop, body.signal_type,
                               body.value, {**body.payload, "_token": receipt["token"]}, ts)
    return receipt


class RegionIn(BaseModel):
    lat: float
    lng: float
    crop: str


@router.post("/intelligence")
async def intelligence(body: RegionIn):
    return get_network().regional_intelligence(body.lat, body.lng, body.crop)


@router.post("/outbreaks/detect")
async def detect(crop: Optional[str] = None):
    return get_network().detect_outbreaks(crop)


@router.get("/outbreaks")
async def outbreaks():
    net = get_network()
    return {"outbreaks": [net._ob(e) for e in net.repo.outbreaks()]}


@router.post("/recommend")
async def recommend(body: RegionIn):
    from network.privacy import geocell
    return get_network().collab.recommend(geocell(body.lat, body.lng), body.crop)


@router.post("/diffuse")
async def diffuse(crop: Optional[str] = None):
    return {"diffused": get_network().diffuse_knowledge(crop)}


@router.get("/knowledge")
async def knowledge(lat: float, lng: float):
    from network.privacy import geocell
    return {"knowledge": get_network().diffusion.knowledge_for(geocell(lat, lng))}


@router.get("/stats")
async def stats():
    return get_network().network_stats()
