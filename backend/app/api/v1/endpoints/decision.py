"""
app/api/v1/endpoints/decision.py — V20 Decision Intelligence API.

POST /api/v1/decision/irrigation   → governed, explained irrigation decision
GET  /api/v1/decision/{id}         → stored decision + explanation (audit)
POST /api/v1/decision/{id}/outcome → report observed outcome (learning loop)
GET  /api/v1/decision/metrics/evaluation → Brier / yield error / calibration
"""

from __future__ import annotations

import dataclasses
import logging
import uuid as uuidlib
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.app.services.advisory_service import (
    CROP_DATA, IRRIGATION_SAVING, SOIL_MULTIPLIER, get_gps,
)
from intelligence import learning
from intelligence.pipeline import decide_irrigation
from intelligence.state import FarmState

logger = logging.getLogger("cropdoctor.api.decision")
router = APIRouter()


class DecisionRequest(BaseModel):
    crop: str
    land_acres: float = Field(..., gt=0, le=1000)
    soil_type: str
    irrigation: str
    days_since_planting: int = Field(..., ge=0, le=400)
    district: str = "Other"
    lat: Optional[float] = Field(None, ge=-90, le=90)
    lng: Optional[float] = Field(None, ge=-180, le=180)
    farmer_id: Optional[str] = None
    farm_id: Optional[str] = None
    max_water_litres: Optional[float] = Field(None, gt=0)
    vision_top_k: Optional[dict[str, float]] = Field(
        None, description="Optional {disease: prob} from /disease/detect for Bayesian update")
    image_quality: float = Field(1.0, ge=0.0, le=1.0)

    @field_validator("crop", mode="before")
    @classmethod
    def _crop(cls, v: str) -> str:
        if v not in CROP_DATA:
            raise ValueError(f"Unsupported crop '{v}'. Supported: {sorted(CROP_DATA)}")
        return v

    @field_validator("soil_type", mode="before")
    @classmethod
    def _soil(cls, v: str) -> str:
        if v not in SOIL_MULTIPLIER:
            raise ValueError(f"Unsupported soil '{v}'. Supported: {sorted(SOIL_MULTIPLIER)}")
        return v

    @field_validator("irrigation", mode="before")
    @classmethod
    def _irr(cls, v: str) -> str:
        if v not in IRRIGATION_SAVING:
            raise ValueError(f"Unsupported method '{v}'. Supported: {sorted(IRRIGATION_SAVING)}")
        return v


class OutcomeRequest(BaseModel):
    action_followed: Optional[bool] = None
    actual_yield_frac: Optional[float] = Field(None, ge=0, le=1.5)
    disease_occurred: Optional[bool] = None
    disease_observed: Optional[str] = None
    actual_rain_mm: Optional[float] = Field(None, ge=0, le=1000)
    notes: Optional[str] = Field(None, max_length=2000)


def _estimate_json(e) -> Optional[dict]:
    return None if e is None else {"value": e.value, "sigma": e.sigma,
                                   "confidence": e.confidence, "evidence": e.evidence}


@router.post("/irrigation")
async def irrigation_decision(req: DecisionRequest):
    lat, lng = req.lat, req.lng
    if lat is None or lng is None:
        lat, lng = get_gps(req.district, default=(20.59, 78.96))
    state = FarmState(
        farm_id=req.farm_id or "", crop=req.crop, soil_type=req.soil_type,
        irrigation_method=req.irrigation, land_acres=req.land_acres,
        days_since_planting=req.days_since_planting,
        lat=lat, lng=lng, district=req.district)

    # V21: attach the learning platform so the decision uses learned params and
    # is recorded as training data (feature snapshot + memory + learning event).
    from agrilearn.api.deps import ensure_hydrated, get_platform, persist
    await ensure_hydrated()
    platform = get_platform()
    d = await decide_irrigation(
        state, vision_top_k=req.vision_top_k, image_quality=req.image_quality,
        max_water_litres=req.max_water_litres or float("inf"),
        platform=platform)
    try:
        await persist()
    except Exception:
        pass

    snapshot = {
        "soil_moisture": _estimate_json(state.soil_moisture),
        "water_deficit": _estimate_json(state.water_deficit),
        "crop_stress": _estimate_json(state.crop_stress),
        "expected_yield_frac": _estimate_json(state.expected_yield_frac),
        "disease_probs": state.disease.probs,
        "growth_stage": state.growth_stage,
    }

    # Persist as experiment (Phase 9) — best-effort, never blocks the response
    try:
        from backend.app.core.database import AsyncSessionLocal
        from backend.app.models.models import DecisionRecord
        async with AsyncSessionLocal() as db:
            rec = DecisionRecord(
                id=uuidlib.UUID(d.decision_id),
                farmer_id=uuidlib.UUID(req.farmer_id) if req.farmer_id else None,
                farm_id=uuidlib.UUID(req.farm_id) if req.farm_id else None,
                action_key=d.action.key if d.action else None,
                tier=d.tier, confidence=d.confidence, utility=d.utility,
                ranking=d.ranking, explanation=d.explanation,
                governance=d.governance,
                engine_health=[dataclasses.asdict(e) for e in d.engine_health],
                state_snapshot=snapshot,
                predicted_yield_frac=(state.expected_yield_frac.value
                                      if state.expected_yield_frac else None),
                predicted_disease_prob=sum(state.disease.probs.values()) or None,
            )
            db.add(rec)
            await db.commit()
    except Exception as exc:
        logger.warning("Decision persistence failed (non-fatal): %s", exc)

    return {
        "decision_id": d.decision_id,
        "tier": d.tier,
        "action": dataclasses.asdict(d.action) if d.action else None,
        "confidence": d.confidence,
        "utility": d.utility,
        "ranking": d.ranking,
        "explanation": d.explanation,
        "governance": d.governance,
        "engine_health": [{"engine": e.engine, "status": e.status,
                           "latency_ms": e.latency_ms,
                           "fallback_used": e.fallback_used,
                           "confidence": e.confidence}
                          for e in d.engine_health],
        "state": snapshot,
    }


@router.get("/{decision_id}")
async def get_decision(decision_id: str):
    try:
        from backend.app.core.database import AsyncSessionLocal
        from backend.app.models.models import DecisionRecord
        from sqlalchemy import select
        async with AsyncSessionLocal() as db:
            rec = (await db.execute(select(DecisionRecord).where(
                DecisionRecord.id == uuidlib.UUID(decision_id)))).scalar_one_or_none()
    except ValueError:
        raise HTTPException(400, "Invalid decision id")
    if rec is None:
        raise HTTPException(404, "Decision not found")
    return {"decision_id": str(rec.id), "tier": rec.tier,
            "action_key": rec.action_key, "confidence": float(rec.confidence or 0),
            "ranking": rec.ranking, "explanation": rec.explanation,
            "governance": rec.governance, "state": rec.state_snapshot,
            "created_at": rec.created_at.isoformat() if rec.created_at else None}


@router.post("/{decision_id}/outcome")
async def report_outcome(decision_id: str, req: OutcomeRequest):
    from backend.app.core.database import AsyncSessionLocal
    from backend.app.models.models import DecisionRecord, OutcomeRecord
    from sqlalchemy import select
    try:
        did = uuidlib.UUID(decision_id)
    except ValueError:
        raise HTTPException(400, "Invalid decision id")
    async with AsyncSessionLocal() as db:
        rec = (await db.execute(select(DecisionRecord).where(
            DecisionRecord.id == did))).scalar_one_or_none()
        if rec is None:
            raise HTTPException(404, "Decision not found")
        score = learning.score_outcome(
            decision_id,
            predicted_disease_prob=rec.predicted_disease_prob,
            disease_occurred=req.disease_occurred,
            predicted_yield_frac=rec.predicted_yield_frac,
            actual_yield_frac=req.actual_yield_frac,
            action_followed=req.action_followed)
        out = OutcomeRecord(
            id=uuidlib.uuid4(), decision_id=did,
            action_followed=req.action_followed,
            actual_yield_frac=req.actual_yield_frac,
            disease_occurred=req.disease_occurred,
            disease_observed=req.disease_observed,
            actual_rain_mm=req.actual_rain_mm,
            disease_brier=score.disease_brier,
            yield_abs_error=score.yield_abs_error,
            notes=req.notes)
        db.add(out)
        await db.commit()
    # V21: fan the outcome out to the learning flywheel (bandit, KG, memory).
    flywheel = None
    try:
        from agrilearn.api.deps import ensure_hydrated, get_platform, persist
        await ensure_hydrated()
        flywheel = get_platform().ingest_feedback(decision_id, req.model_dump(exclude_none=True))
        await persist()
    except Exception as exc:
        logger.warning("platform outcome fan-out failed (non-fatal): %s", exc)
    return {"decision_id": decision_id, "disease_brier": score.disease_brier,
            "yield_abs_error": score.yield_abs_error, "recorded": True,
            "flywheel": flywheel}


@router.get("/metrics/evaluation")
async def evaluation_metrics():
    """Evaluation Engine: aggregate Brier, yield error, acceptance, calibration."""
    from backend.app.core.database import AsyncSessionLocal
    from backend.app.models.models import DecisionRecord, OutcomeRecord
    from sqlalchemy import select
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(OutcomeRecord, DecisionRecord.predicted_disease_prob)
            .join(DecisionRecord, OutcomeRecord.decision_id == DecisionRecord.id)
        )).all()
    scores, pairs = [], []
    for out, pred_prob in rows:
        scores.append(learning.OutcomeScore(
            decision_id=str(out.decision_id),
            disease_brier=out.disease_brier,
            yield_abs_error=out.yield_abs_error,
            action_followed=out.action_followed))
        if pred_prob is not None and out.disease_occurred is not None:
            pairs.append((float(pred_prob), 1.0 if out.disease_occurred else 0.0))
    rep = learning.evaluate(scores, pairs)
    return dataclasses.asdict(rep)
