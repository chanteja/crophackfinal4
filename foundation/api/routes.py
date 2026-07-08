"""
foundation/api/routes.py — /api/v1/foundation/* endpoints (additive).

One shared representation → embedding, multi-domain prediction, retrieval,
adapters, continual feedback. A twin-backed variant predicts all seven domains
directly from the live digital twin.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from foundation.schema import DOMAINS, FoundationInput
from foundation.service import FoundationService

router = APIRouter(prefix="/api/v1/foundation", tags=["foundation-model"])


class InputModel(BaseModel):
    crop: str = "Rice"
    soil_type: str = "Loamy"
    stage: str = "mid"
    temp_c: float = 30.0
    rain_mm: float = 5.0
    humidity_pct: float = 60.0
    irrigation_mm: float = 0.0
    soil_moisture_pct: float = 60.0
    fertilizer_delay_days: float = 0.0
    nitrogen_index: float = 0.6
    disease_pressure: float = 0.1
    market_price: float = 2000.0
    days_since_planting: int = 45
    ndvi: float = 0.6
    lat: float = 20.59


def _inp(b: "InputModel") -> FoundationInput:
    return FoundationInput(**b.model_dump())


class ObserveIn(InputModel):
    key: str = "obs"
    outcomes: dict[str, float] = Field(default_factory=dict)


@router.get("/info")
async def info():
    return FoundationService().info()


@router.post("/embed")
async def embed(body: InputModel):
    return {"embedding": FoundationService().embed(_inp(body))}


@router.post("/predict")
async def predict(body: InputModel):
    return {"predictions": FoundationService().predict_all(_inp(body))}


@router.post("/predict/{domain}")
async def predict_domain(domain: str, body: InputModel):
    return {"domain": domain, "value": FoundationService().predict(_inp(body), domain)}


@router.post("/retrieve")
async def retrieve(body: InputModel, k: int = 8):
    rows = FoundationService().retrieve(_inp(body), k=k)
    return {"neighbors": [{"key": r["key"], "similarity": r["similarity"],
                           "outcome": r.get("outcome")} for r in rows]}


@router.post("/augmented/{domain}")
async def augmented(domain: str, body: InputModel):
    return FoundationService().augmented(_inp(body), domain)


@router.post("/observe")
async def observe(body: ObserveIn):
    svc = FoundationService()
    inp = FoundationInput(**{k: v for k, v in body.model_dump().items()
                             if k not in ("key", "outcomes")})
    errs = svc.observe(body.key, inp, body.outcomes)
    return {"updated": errs, "rolling_error":
            {d: svc.model.rolling_error(d) for d in body.outcomes}}


@router.post("/{farm_id}/predict-from-twin")
async def predict_from_twin(farm_id: str):
    from twin.api.deps import ensure_hydrated, get_twin
    await ensure_hydrated()
    state = get_twin().get_state(farm_id)
    if state is None:
        return {"farm_id": farm_id, "known": False}
    svc = FoundationService()
    inp = svc.input_from_twin(state)
    return {"farm_id": farm_id, "predictions": svc.predict_all(inp),
            "embedding_dim": svc.model.encoder.H}
