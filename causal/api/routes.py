"""
causal/api/routes.py — /api/v1/causal/* endpoints (additive; nothing removed).

Exposes causal prediction, intervention, counterfactuals, treatment effects,
root-cause analysis, and the four product questions (why / what-caused /
what-if-irrigation / what-if-fertilizer-delay), plus a twin-backed variant.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from causal.service import CausalEngine

router = APIRouter(prefix="/api/v1/causal", tags=["causal"])


class Config(BaseModel):
    crop: str = "Rice"
    soil_type: str = "Loamy"
    stage: str = "mid"
    lat: float = 20.59
    horizon_days: int = 7
    exogenous: dict[str, float] = Field(default_factory=dict)
    overrides: dict[str, float] = Field(default_factory=dict)
    outcome: str = "yield"


def _engine(cfg: Config) -> CausalEngine:
    return CausalEngine(crop=cfg.crop, soil_type=cfg.soil_type, stage=cfg.stage,
                        lat=cfg.lat, horizon_days=cfg.horizon_days)


@router.get("/graph")
async def graph():
    return CausalEngine().graph()


@router.post("/predict")
async def predict(cfg: Config):
    return _engine(cfg).predict(**cfg.exogenous)


@router.post("/why")
async def why(cfg: Config):
    return _engine(cfg).why(outcome=cfg.outcome, overrides=cfg.overrides or None,
                            **cfg.exogenous)


class WhatCausedIn(Config):
    variable: str = "yield"


@router.post("/what-caused")
async def what_caused(cfg: WhatCausedIn):
    return _engine(cfg).what_caused(cfg.variable, overrides=cfg.overrides or None,
                                    **cfg.exogenous)


class IrrigationIn(Config):
    new_irrigation_mm: float


@router.post("/what-if/irrigation")
async def what_if_irrigation(cfg: IrrigationIn):
    return _engine(cfg).what_if_irrigation(cfg.new_irrigation_mm, outcome=cfg.outcome,
                                           overrides=cfg.overrides or None, **cfg.exogenous)


class FertilizerIn(Config):
    delay_days: float


@router.post("/what-if/fertilizer-delay")
async def what_if_fertilizer_delay(cfg: FertilizerIn):
    return _engine(cfg).what_if_fertilizer_delay(cfg.delay_days, outcome=cfg.outcome,
                                                 overrides=cfg.overrides or None,
                                                 **cfg.exogenous)


@router.post("/root-cause")
async def root_cause(cfg: Config):
    return _engine(cfg).root_cause(outcome=cfg.outcome, overrides=cfg.overrides or None,
                                   **cfg.exogenous)


class EffectIn(Config):
    treatment: str = "irrigation_mm"
    treat: float = 40.0
    control: float = 0.0
    n: int = 500


@router.post("/effect")
async def effect(cfg: EffectIn):
    return _engine(cfg).ate(treatment=cfg.treatment, treat=cfg.treat,
                            control=cfg.control, outcome=cfg.outcome, n=cfg.n)


@router.post("/{farm_id}/why-from-twin")
async def why_from_twin(farm_id: str, outcome: str = "yield"):
    """Explain the live twin's projected outcome causally."""
    from twin.api.deps import ensure_hydrated, get_twin
    await ensure_hydrated()
    state = get_twin().get_state(farm_id)
    if state is None:
        return {"farm_id": farm_id, "known": False}
    eng = CausalEngine(**CausalEngine.config_from_twin(state))
    exo = CausalEngine.exogenous_from_twin(state)
    return eng.qa.why(exo, outcome=outcome)
