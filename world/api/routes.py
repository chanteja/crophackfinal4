"""
world/api/routes.py — /api/v1/world/* endpoints (additive; nothing removed).

Country discovery + profiles, unit conversion, crop/climate ontology lookups,
localisation, regional knowledge, and jurisdiction policy checks — all served
from configuration. A new country appears here the moment its pack is added to
the config directory; no code deploy.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from world.service import WorldService

router = APIRouter(prefix="/api/v1/world", tags=["worldwide"])
_WS: Optional[WorldService] = None


def _ws() -> WorldService:
    global _WS
    if _WS is None:
        _WS = WorldService()
    return _WS


@router.get("/countries")
async def countries():
    ws = _ws()
    return {"countries": ws.countries(), "load_errors": ws.registry.errors}


@router.get("/countries/{code}")
async def country_profile(code: str, lang: Optional[str] = None):
    ctx = _ws().for_country(code, lang)
    return ctx.profile() if ctx else {"code": code, "known": False}


class ConvertIn(BaseModel):
    value: float
    from_unit: str
    to_unit: str
    crop: Optional[str] = None
    country: Optional[str] = None


@router.post("/convert")
async def convert(body: ConvertIn):
    ws = _ws()
    reg = (ws.for_country(body.country).units if body.country
           and ws.for_country(body.country) else __import__(
               "world.units", fromlist=["UnitRegistry"]).UnitRegistry())
    try:
        out = reg.convert(body.value, body.from_unit, body.to_unit, crop=body.crop)
    except ValueError as exc:
        return {"error": str(exc)}
    return {"value": body.value, "from": body.from_unit, "to": body.to_unit,
            "result": out}


@router.get("/crops/resolve")
async def resolve_crop(name: str, lang: Optional[str] = None):
    ws = _ws()
    canonical = ws.crops.resolve(name, lang)
    return {"query": name, "canonical": canonical,
            "physics_key": ws.crops.physics_key(canonical) if canonical else None,
            "record": ws.crops.get(canonical) if canonical else None}


@router.get("/crops")
async def crops():
    return {"crops": _ws().crops.all_ids()}


@router.get("/climate/{zone}")
async def climate(zone: str):
    return _ws().climate.agronomic_defaults(zone)


class LocalizeIn(BaseModel):
    key: str
    lang: str = "en"
    params: dict[str, Any] = Field(default_factory=dict)


@router.post("/localize")
async def localize(body: LocalizeIn):
    ws = _ws()
    return {"text": ws.l10n.translate(body.key, body.lang, **body.params),
            "rtl": ws.l10n.is_rtl(body.lang)}


@router.get("/countries/{code}/knowledge")
async def knowledge(code: str, crop: str):
    ctx = _ws().for_country(code)
    return ctx.crop_knowledge(crop) if ctx else {"code": code, "known": False}


class PolicyIn(BaseModel):
    action: Optional[str] = None
    inputs: list[str] = Field(default_factory=list)
    variables: dict[str, float] = Field(default_factory=dict)
    climate_zone: Optional[str] = None


@router.post("/countries/{code}/policy")
async def policy(code: str, body: PolicyIn):
    ctx = _ws().for_country(code)
    if ctx is None:
        return {"code": code, "known": False}
    decisions = ctx.policy.evaluate(action=body.action, inputs=body.inputs,
                                    variables=body.variables,
                                    climate_zone=body.climate_zone)
    return {"country": code, "decisions": [d.__dict__ for d in decisions]}


class AdvisoryIn(BaseModel):
    action: str = "irrigate_today"
    amount_mm: float = 0.0
    climate_zone: Optional[str] = None
    lang: Optional[str] = None


@router.post("/countries/{code}/advisory")
async def advisory(code: str, body: AdvisoryIn):
    ctx = _ws().for_country(code, body.lang)
    if ctx is None:
        return {"code": code, "known": False}
    return ctx.localized_irrigation(body.action, amount_mm=body.amount_mm,
                                    climate_zone=body.climate_zone)
