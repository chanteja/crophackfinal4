"""
app/api/v1/endpoints/farmer.py — Farmer profile CRUD + farm management.

v8 Fix:
  - Phone validation: only length was checked (10-15 chars). An entry like
    "abcdefghij" (10 chars, no digits) would be accepted. Added regex
    validator: strips leading +, requires 10-15 digits.

Routes:
  POST /api/v1/farmers/                   → Create farmer profile
  GET  /api/v1/farmers/{id}               → Get farmer + farms
  PUT  /api/v1/farmers/{id}               → Update profile
  POST /api/v1/farmers/{id}/farms         → Add a farm
  PUT  /api/v1/farmers/{id}/farms/{fid}   → Update farm GPS / crop
"""

import re
import uuid
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.app.core.database import get_db
from backend.app.models.models import Farmer, Farm

router = APIRouter()
logger = logging.getLogger(__name__)

# Matches +91XXXXXXXXXX, 91XXXXXXXXXX, 10-digit, or 11-15 digit numbers
_PHONE_RE = re.compile(r"^\+?\d{10,15}$")


class FarmerCreate(BaseModel):
    phone:    str = Field(..., min_length=10, max_length=16, description="+91XXXXXXXXXX format")
    name:     Optional[str] = None
    state:    Optional[str] = None
    district: Optional[str] = None
    village:  Optional[str] = None
    language: str = "hi"

    # FIX: validate phone is actually digits (not just the right length)
    @field_validator("phone", mode="before")
    @classmethod
    def phone_must_be_digits(cls, v: str) -> str:
        v = v.strip()
        if not _PHONE_RE.match(v):
            raise ValueError(
                "Phone must be 10-15 digits, optionally prefixed with +. "
                "Example: +919876543210 or 9876543210."
            )
        return v


class FarmerUpdate(BaseModel):
    name:      Optional[str] = None
    state:     Optional[str] = None
    district:  Optional[str] = None
    village:   Optional[str] = None
    language:  Optional[str] = None
    alerts_on: Optional[bool] = None


class FarmCreate(BaseModel):
    name:         Optional[str] = "My Farm"
    area_acres:   Optional[float] = Field(None, gt=0, le=10000)
    soil_type:    Optional[str] = None
    current_crop: Optional[str] = None
    plant_date:   Optional[str] = None   # YYYY-MM-DD
    lat:          Optional[float] = Field(None, ge=-90,  le=90)
    lng:          Optional[float] = Field(None, ge=-180, le=180)


class FarmUpdate(FarmCreate):
    pass


def _farmer_response(farmer: Farmer, farms: list) -> dict:
    return {
        "id":         str(farmer.id),
        "phone":      farmer.phone,
        "name":       farmer.name,
        "state":      farmer.state,
        "district":   farmer.district,
        "village":    farmer.village,
        "language":   farmer.language,
        "alerts_on":  farmer.alerts_on,
        "created_at": farmer.created_at.isoformat() if farmer.created_at else None,
        "farms": [
            {
                "id":           str(f.id),
                "name":         f.name,
                "area_acres":   float(f.area_acres) if f.area_acres else None,
                "soil_type":    f.soil_type,
                "current_crop": f.current_crop,
                "plant_date":   f.plant_date.isoformat() if f.plant_date else None,
                "lat":          f.lat,
                "lng":          f.lng,
            }
            for f in farms
        ],
    }


@router.post("/", status_code=201)
async def create_farmer(body: FarmerCreate, db: AsyncSession = Depends(get_db)):
    """Register a new farmer. Phone number is the unique identifier."""
    existing = await db.execute(select(Farmer).where(Farmer.phone == body.phone))
    if existing.scalar_one_or_none():
        raise HTTPException(409, f"A farmer with phone {body.phone} already exists.")

    farmer = Farmer(**body.model_dump())
    db.add(farmer)
    await db.commit()
    await db.refresh(farmer)
    return _farmer_response(farmer, [])


@router.get("/{farmer_id}")
async def get_farmer(farmer_id: str, db: AsyncSession = Depends(get_db)):
    """Get farmer profile with all associated farms."""
    try:
        fid = uuid.UUID(farmer_id)
    except ValueError:
        raise HTTPException(400, "Invalid farmer ID format.")

    farmer = (await db.execute(select(Farmer).where(Farmer.id == fid))).scalar_one_or_none()
    if not farmer:
        raise HTTPException(404, "Farmer not found.")

    farms = (await db.execute(select(Farm).where(Farm.farmer_id == fid))).scalars().all()
    return _farmer_response(farmer, farms)


@router.put("/{farmer_id}")
async def update_farmer(
    farmer_id: str,
    body: FarmerUpdate,
    db: AsyncSession = Depends(get_db),
):
    try:
        fid = uuid.UUID(farmer_id)
    except ValueError:
        raise HTTPException(400, "Invalid farmer ID format.")

    farmer = (await db.execute(select(Farmer).where(Farmer.id == fid))).scalar_one_or_none()
    if not farmer:
        raise HTTPException(404, "Farmer not found.")

    for field, value in body.model_dump(exclude_none=True).items():
        setattr(farmer, field, value)

    await db.commit()
    await db.refresh(farmer)
    farms = (await db.execute(select(Farm).where(Farm.farmer_id == fid))).scalars().all()
    return _farmer_response(farmer, farms)


@router.post("/{farmer_id}/farms", status_code=201)
async def add_farm(
    farmer_id: str,
    body: FarmCreate,
    db: AsyncSession = Depends(get_db),
):
    """Add a new farm plot to a farmer's profile. Store GPS for hyperlocal weather."""
    try:
        fid = uuid.UUID(farmer_id)
    except ValueError:
        raise HTTPException(400, "Invalid farmer ID format.")

    farmer = (await db.execute(select(Farmer).where(Farmer.id == fid))).scalar_one_or_none()
    if not farmer:
        raise HTTPException(404, "Farmer not found.")

    farm = Farm(farmer_id=fid, **body.model_dump(exclude_none=True))
    db.add(farm)
    await db.commit()
    await db.refresh(farm)

    return {
        "id":           str(farm.id),
        "name":         farm.name,
        "area_acres":   float(farm.area_acres) if farm.area_acres else None,
        "soil_type":    farm.soil_type,
        "current_crop": farm.current_crop,
        "lat":          farm.lat,
        "lng":          farm.lng,
        "message":      "Farm added. GPS coordinates will be used for live weather advisory.",
    }


@router.put("/{farmer_id}/farms/{farm_id}")
async def update_farm(
    farmer_id: str,
    farm_id:   str,
    body: FarmUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Update farm details — especially lat/lng when GPS is available."""
    try:
        fid  = uuid.UUID(farmer_id)
        fmid = uuid.UUID(farm_id)
    except ValueError:
        raise HTTPException(400, "Invalid ID format.")

    farm = (
        await db.execute(
            select(Farm).where(Farm.id == fmid, Farm.farmer_id == fid)
        )
    ).scalar_one_or_none()

    if not farm:
        raise HTTPException(404, "Farm not found.")

    for field, value in body.model_dump(exclude_none=True).items():
        setattr(farm, field, value)

    await db.commit()
    await db.refresh(farm)
    return {"message": "Farm updated.", "lat": farm.lat, "lng": farm.lng}
