"""
app/api/v1/endpoints/disease.py — Disease detection endpoint.

v8 Fixes:
  - CRITICAL: limiter._check_request_limit() was a private non-existent method
    causing AttributeError on every /detect call. Fixed: use @limiter.limit()
    decorator (the correct slowapi public API).
  - CRITICAL: `from app.main import limiter` inside the handler caused a
    circular import (main.py imports disease.py imports main.py). Fixed:
    limiter is now a standalone singleton in app/core/limiter.py.
  - UUID validation for farmer_id/farm_id moved before ML inference so we
    fail fast with a clear 400 instead of a cryptic background-task failure.
  - farmer_id, farm_id, channel use Form(None/default) for multipart (v7).
"""

import uuid
import logging
from typing import Optional

from fastapi import APIRouter, File, Form, UploadFile, HTTPException, Depends, BackgroundTasks, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from backend.app.core.database import get_db
from backend.app.core.limiter import limiter
from backend.app.models.models import DiseaseDetection
from backend.app.services.disease_service import disease_service
from backend.app.services.storage_service import StorageService

router  = APIRouter()
storage = StorageService()
logger  = logging.getLogger(__name__)

ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_SIZE_BYTES  = 10 * 1024 * 1024  # 10 MB


class FeedbackRequest(BaseModel):
    correct: bool
    correct_label: Optional[str] = None


class DetectionResponse(BaseModel):
    detection_id: str
    disease: str
    confidence: float
    confidence_pct: int
    risk: str
    emoji: str
    description: str
    organic_treatment: list
    chemical_treatment: list
    prevention: list
    top_alternatives: list
    uncertain: bool
    image_url: Optional[str] = None


# FIX: @limiter.limit() decorator is the correct slowapi public API.
# Previous code called limiter._check_request_limit() (private, non-existent)
# which raised AttributeError on every request — endpoint was 100% broken.
@router.post("/detect", response_model=DetectionResponse)
@limiter.limit("5/minute")
async def detect_disease(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    farmer_id: Optional[str] = Form(None),
    farm_id:   Optional[str] = Form(None),
    channel:   str           = Form("web"),
):
    """
    Upload a crop photo → AI disease diagnosis.
    Rate limited: 5 requests/minute per IP (protects Roboflow quota).
    """
    if file.content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(400, f"Only JPEG, PNG, or WebP accepted. Got: {file.content_type}")

    image_bytes = await file.read()

    if len(image_bytes) > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(400, "Image too large. Maximum size is 10 MB.")
    if len(image_bytes) < 1000:
        raise HTTPException(400, "Image too small or corrupt.")

    # Validate UUIDs before ML inference so caller gets a clear 400
    farmer_uuid: Optional[uuid.UUID] = None
    farm_uuid:   Optional[uuid.UUID] = None
    if farmer_id:
        try:
            farmer_uuid = uuid.UUID(farmer_id)
        except ValueError:
            raise HTTPException(400, "farmer_id is not a valid UUID.")
    if farm_id:
        try:
            farm_uuid = uuid.UUID(farm_id)
        except ValueError:
            raise HTTPException(400, "farm_id is not a valid UUID.")

    try:
        result = await disease_service.detect_from_bytes(image_bytes)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        logger.exception("Disease detection failed")
        raise HTTPException(500, "Detection failed. Please try again.")

    detection_id = str(uuid.uuid4())
    s3_key = f"detections/{detection_id}.jpg"

    async def _save_async():
        try:
            from backend.app.core.database import AsyncSessionLocal
            image_url = await storage.upload(image_bytes, s3_key, content_type="image/jpeg")
            async with AsyncSessionLocal() as bg_db:
                detection = DiseaseDetection(
                    id=uuid.UUID(detection_id),
                    farmer_id=farmer_uuid,
                    farm_id=farm_uuid,
                    image_s3_key=s3_key,
                    image_url=image_url,
                    disease=result.disease,
                    confidence=result.confidence,
                    top_3=result.top_3,
                    model_version=result.model_version,
                    channel=channel,
                )
                bg_db.add(detection)
                await bg_db.commit()
        except Exception as e:
            logger.warning(f"Background save failed: {e}")

    background_tasks.add_task(_save_async)

    remedy = result.remedy
    return DetectionResponse(
        detection_id=detection_id,
        disease=result.disease,
        confidence=result.confidence,
        confidence_pct=round(result.confidence * 100),
        risk=remedy.get("risk", "Unknown"),
        emoji=remedy.get("emoji", "🌿"),
        description=remedy.get("description", ""),
        organic_treatment=remedy.get("organic", []),
        chemical_treatment=remedy.get("chemical", []),
        prevention=remedy.get("prevention", []),
        top_alternatives=result.top_3[1:] if len(result.top_3) > 1 else [],
        uncertain=result.uncertain,
        image_url=None,
    )


@router.post("/{detection_id}/feedback")
async def submit_feedback(
    detection_id: str,
    feedback: FeedbackRequest,
    db: AsyncSession = Depends(get_db),
):
    """Farmer feedback for model retraining. 'Was this diagnosis correct?'"""
    try:
        det_uuid = uuid.UUID(detection_id)
    except ValueError:
        raise HTTPException(400, "Invalid detection ID.")

    stmt = select(DiseaseDetection).where(DiseaseDetection.id == det_uuid)
    det  = (await db.execute(stmt)).scalar_one_or_none()
    if not det:
        raise HTTPException(404, "Detection not found.")

    det.expert_label = det.disease if feedback.correct else (feedback.correct_label or "incorrect")
    await db.commit()
    return {"message": "Feedback saved. Thank you for helping improve CropDoctor AI! 🙏"}


@router.get("/history/{farmer_id}")
async def get_detection_history(
    farmer_id: str,
    limit: int = 10,
    db: AsyncSession = Depends(get_db),
):
    """Return a farmer's last N disease detections."""
    try:
        f_uuid = uuid.UUID(farmer_id)
    except ValueError:
        raise HTTPException(400, "Invalid farmer ID.")

    stmt = (
        select(DiseaseDetection)
        .where(DiseaseDetection.farmer_id == f_uuid)
        .order_by(desc(DiseaseDetection.detected_at))
        .limit(min(limit, 50))
    )
    dets = (await db.execute(stmt)).scalars().all()

    return [
        {
            "id": str(d.id),
            "disease": d.disease,
            "confidence_pct": round(float(d.confidence or 0) * 100),
            "detected_at": d.detected_at.isoformat() if d.detected_at else None,
            "image_url": d.image_url,
            "channel": d.channel,
        }
        for d in dets
    ]
