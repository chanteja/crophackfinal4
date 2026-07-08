"""
app/api/v1/endpoints/advisory.py

v7 Fixes:
  - @validator (Pydantic v1) → @field_validator with @classmethod (Pydantic v2)
    This was a crash-on-import bug — the entire advisory route returned 500.
  - Import dataclasses at top level (minor cleanliness)
"""

import dataclasses
import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.app.services.advisory_service import advisory_service, CROP_DATA, SOIL_MULTIPLIER, IRRIGATION_SAVING

logger = logging.getLogger(__name__)
router = APIRouter()


class WaterRequest(BaseModel):
    crop:        str
    land_acres:  float = Field(..., gt=0, le=1000, description="Farm size in acres")
    soil_type:   str
    irrigation:  str
    plant_date:  str   = Field(..., description="Planting date in YYYY-MM-DD format")
    lat:         Optional[float] = Field(None, ge=-90,  le=90)
    lng:         Optional[float] = Field(None, ge=-180, le=180)

    # FIX: @validator (Pydantic v1) → @field_validator (Pydantic v2)
    # The old syntax caused PydanticUserError crash-on-import with pydantic>=2.0
    @field_validator("crop", mode="before")
    @classmethod
    def crop_must_be_supported(cls, v: str) -> str:
        if v not in CROP_DATA:
            raise ValueError(f"Unsupported crop '{v}'. Supported: {sorted(CROP_DATA.keys())}")
        return v

    @field_validator("soil_type", mode="before")
    @classmethod
    def soil_must_be_valid(cls, v: str) -> str:
        if v not in SOIL_MULTIPLIER:
            raise ValueError(f"Unknown soil type. Use: {list(SOIL_MULTIPLIER.keys())}")
        return v

    @field_validator("irrigation", mode="before")
    @classmethod
    def irrigation_must_be_valid(cls, v: str) -> str:
        if v not in IRRIGATION_SAVING:
            raise ValueError(f"Unknown irrigation method. Use: {list(IRRIGATION_SAVING.keys())}")
        return v

    @field_validator("plant_date", mode="before")
    @classmethod
    def date_must_be_valid_and_past(cls, v: str) -> str:
        try:
            d = date.fromisoformat(v)
        except ValueError:
            raise ValueError("Invalid date. Use YYYY-MM-DD format (e.g. 2025-11-15).")
        if d > date.today():
            raise ValueError("Planting date cannot be in the future.")
        return v


@router.post("/water")
async def get_water_advisory(req: WaterRequest):
    """
    Calculate a 7-day water advisory for a farm.

    Uses live OpenWeatherMap forecast if lat/lng are provided.
    Falls back to conservative regional estimates if not.
    """
    try:
        result = await advisory_service.calculate_advisory(
            crop=req.crop,
            land_acres=req.land_acres,
            soil_type=req.soil_type,
            irrigation=req.irrigation,
            plant_date_str=req.plant_date,
            lat=req.lat or 20.5937,   # India centroid fallback
            lng=req.lng or 78.9629,
        )
        return dataclasses.asdict(result)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception:
        logger.exception("Advisory calculation failed")
        raise HTTPException(status_code=500, detail="Advisory calculation failed. Please try again.")


@router.get("/crops")
async def list_crops():
    """Return all supported crops with metadata."""
    return [
        {
            "name":              crop,
            "season":            data["season"],
            "duration_days":     data["duration"],
            "early_stage_days":  data["early_max"],
            "mid_stage_days":    data["mid_max"],
        }
        for crop, data in CROP_DATA.items()
    ]


@router.get("/soils")
async def list_soils():
    """Return all supported soil types with water multipliers."""
    return [
        {
            "type":             soil,
            "water_multiplier": data["mult"],
            "description":      data["desc"],
        }
        for soil, data in SOIL_MULTIPLIER.items()
    ]


@router.get("/irrigation-methods")
async def list_irrigation():
    """Return supported irrigation methods with efficiency savings."""
    return [
        {"method": method, "water_saving_pct": saving}
        for method, saving in IRRIGATION_SAVING.items()
    ]
