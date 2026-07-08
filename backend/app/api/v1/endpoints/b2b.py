"""
backend/app/api/v1/endpoints/b2b.py — CropDoctor V17 B2B Data API
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Revenue-generating B2B API. Sold to seed companies, crop insurers,
and state agriculture departments.

Authentication: API key via X-API-Key header.
Rate limiting:  100 req/min (standard) / 1000 req/min (enterprise)
Pricing tiers:
  STARTER   ₹50K/month  — district heatmap, 30-day lookback
  PRO       ₹2L/month   — state summaries, 90-day, weekly reports
  ENTERPRISE ₹5L/month  — raw event stream, custom geofence alerts

All endpoints respond in < 100ms using materialized views + Redis cache.
"""

from __future__ import annotations

import hashlib
import logging
import os
import secrets
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from backend.app.core.database import get_db
from backend.app.services.heatmap_service import (
    get_district_heatmap,
    get_state_summary,
    get_district_summary_list,
    compute_outbreak_alerts,
    generate_weekly_report,
    DiseaseHotspot,
    StateSummary,
    DistrictSummary,
)

logger = logging.getLogger("cropdoctor.b2b_api")
router = APIRouter(prefix="/api/v1/b2b", tags=["B2B Data API"])

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# ── Tier definitions ─────────────────────────────────────────────────────────

TIERS = {
    "STARTER":    {"max_days": 30,  "rate_limit": 100,  "raw_events": False, "weekly_report": False},
    "PRO":        {"max_days": 90,  "rate_limit": 500,  "raw_events": False, "weekly_report": True},
    "ENTERPRISE": {"max_days": 365, "rate_limit": 2000, "raw_events": True,  "weekly_report": True},
}

# ── Pydantic Models ───────────────────────────────────────────────────────────

class ApiKeyInfo(BaseModel):
    customer_name: str
    tier: str
    key_hash: str
    monthly_calls: int = 0
    created_at: str = ""
    active: bool = True


class HeatmapResponse(BaseModel):
    generated_at: str
    period_days: int
    total_hotspots: int
    hotspots: list[dict]
    metadata: dict


class AlertResponse(BaseModel):
    generated_at: str
    alert_count: int
    alerts: list[dict]


# ── API Key Authentication ────────────────────────────────────────────────────

def _hash_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


async def _validate_api_key(
    x_api_key: str = Header(..., alias="X-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> ApiKeyInfo:
    """
    Validate B2B API key and return customer info.
    Keys are stored as SHA-256 hashes — never plaintext.
    """
    if not x_api_key or len(x_api_key) < 32:
        raise HTTPException(status_code=401, detail="Invalid API key format")

    key_hash = _hash_key(x_api_key)

    # Check Redis cache first (avoid DB hit on every request)
    try:
        from backend.app.core.database import get_redis
        r = await get_redis()
        if r:
            cached = await r.get(f"apikey:{key_hash}")
            if cached:
                import json
                data = json.loads(cached)
                if not data.get("active"):
                    raise HTTPException(status_code=401, detail="API key inactive")
                return ApiKeyInfo(**data)
    except HTTPException:
        raise
    except Exception:
        pass  # Fall through to DB

    try:
        result = await db.execute(
            text("SELECT * FROM b2b_api_keys WHERE key_hash = :h AND active = true"),
            {"h": key_hash}
        )
        row = result.mappings().fetchone()
        if not row:
            raise HTTPException(status_code=401, detail="API key not found or inactive")

        info = ApiKeyInfo(
            customer_name=row["customer_name"],
            tier=row["tier"],
            key_hash=key_hash,
            monthly_calls=row.get("monthly_calls", 0),
            created_at=str(row.get("created_at", "")),
            active=True,
        )

        # Cache for 5 minutes using shared pool
        try:
            import json
            from backend.app.core.database import get_redis as _gr
            r = await _gr()
            if r:
                await r.setex(f"apikey:{key_hash}", 300, json.dumps(info.dict()))
        except Exception:
            pass

        # Increment monthly usage (fire-and-forget)
        await db.execute(
            text("UPDATE b2b_api_keys SET monthly_calls = monthly_calls + 1, last_used_at = NOW() WHERE key_hash = :h"),
            {"h": key_hash}
        )
        await db.commit()

        return info
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"API key validation error: {exc}")
        raise HTTPException(status_code=500, detail="Auth service error")


def _require_tier(info: ApiKeyInfo, min_tier: str) -> None:
    tier_order = list(TIERS.keys())
    if tier_order.index(info.tier) < tier_order.index(min_tier):
        raise HTTPException(
            status_code=403,
            detail=f"This endpoint requires {min_tier} tier or higher. "
                   f"Current tier: {info.tier}. Upgrade at cropdoctor.in/pricing"
        )


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/heatmap", response_model=HeatmapResponse,
            summary="Disease Heatmap",
            description="Returns geo-tagged disease hotspots aggregated by district. "
                        "Available to all tiers. Cached, sub-50ms response.")
async def heatmap(
    state: Optional[str] = Query(None, description="Filter by state name (e.g., 'Andhra Pradesh')"),
    days: int = Query(30, ge=7, le=365, description="Lookback period in days"),
    min_cases: int = Query(2, ge=1, le=100, description="Minimum cases per hotspot"),
    key_info: ApiKeyInfo = Depends(_validate_api_key),
    db: AsyncSession = Depends(get_db),
):
    # Tier cap on days_back
    max_days = TIERS[key_info.tier]["max_days"]
    if days > max_days:
        days = max_days

    hotspots = await get_district_heatmap(db, state=state, days_back=days, min_cases=min_cases)

    return {
        "generated_at": datetime.utcnow().isoformat(),
        "period_days": days,
        "total_hotspots": len(hotspots),
        "hotspots": [
            {
                "district": h.district,
                "state": h.state,
                "lat": h.lat,
                "lng": h.lng,
                "disease": h.common_name,
                "crop": h.affected_crop,
                "cases": h.case_count,
                "risk": h.risk_level,
                "trend": h.week_trend,
                "last_seen": h.last_reported,
            }
            for h in hotspots
        ],
        "metadata": {
            "customer": key_info.customer_name,
            "tier": key_info.tier,
            "data_freshness_minutes": 60,
        }
    }


@router.get("/alerts",
            summary="Emerging Outbreak Alerts",
            description="Real-time alerts for diseases showing 2x+ weekly surge. PRO+ tier.")
async def outbreak_alerts(
    key_info: ApiKeyInfo = Depends(_validate_api_key),
    db: AsyncSession = Depends(get_db),
):
    _require_tier(key_info, "PRO")
    alerts = await compute_outbreak_alerts(db)
    return {
        "generated_at": datetime.utcnow().isoformat(),
        "alert_count": len(alerts),
        "alerts": alerts,
    }


@router.get("/state/{state}",
            summary="State Disease Summary",
            description="Aggregated state-level disease intelligence. PRO+ tier.")
async def state_summary(
    state: str,
    key_info: ApiKeyInfo = Depends(_validate_api_key),
    db: AsyncSession = Depends(get_db),
):
    _require_tier(key_info, "PRO")
    summary = await get_state_summary(db, state=state)
    if not summary:
        raise HTTPException(status_code=404, detail=f"No data for state: {state}")

    districts = await get_district_summary_list(db, state=state)
    return {
        "state": summary.state,
        "active_outbreaks": summary.active_outbreaks,
        "districts_reporting": summary.total_districts_reporting,
        "farmers_served": summary.farmers_served,
        "top_threats": summary.top_threats,
        "district_breakdown": [
            {
                "district": d.district,
                "calls": d.total_calls,
                "detections": d.disease_detections,
                "alert_level": d.alert_level,
                "top_disease": d.top_disease,
                "wow_change_pct": d.week_over_week,
            }
            for d in districts
        ],
        "advisory_date": summary.advisory_date,
    }


@router.get("/weekly-report",
            summary="Weekly Disease Intelligence Report",
            description="Full weekly PDF/JSON report across all states. PRO+ tier.")
async def weekly_report(
    states: str = Query("Andhra Pradesh,Telangana,Punjab,Maharashtra",
                        description="Comma-separated state names"),
    key_info: ApiKeyInfo = Depends(_validate_api_key),
    db: AsyncSession = Depends(get_db),
):
    _require_tier(key_info, "PRO")
    state_list = [s.strip() for s in states.split(",") if s.strip()]
    report = await generate_weekly_report(db, state_list)
    return {
        "report_id": report.report_id,
        "generated_at": report.generated_at,
        "period": {"start": report.period_start, "end": report.period_end},
        "state_summaries": [
            {"state": s.state, "outbreaks": s.active_outbreaks,
             "farmers": s.farmers_served, "threats": s.top_threats}
            for s in report.state_summaries
        ],
        "top_hotspots": [
            {"district": h.district, "disease": h.common_name,
             "cases": h.case_count, "risk": h.risk_level}
            for h in report.hotspots[:20]
        ],
        "new_outbreaks": report.new_outbreaks[:10],
        "recommendations": report.recommendations,
    }


# ── Admin: API Key Management ─────────────────────────────────────────────────

@router.post("/admin/keys",
             summary="Create B2B API Key (internal admin only)",
             include_in_schema=False)
async def create_api_key(
    customer_name: str,
    tier: str = "STARTER",
    admin_secret: str = Header(..., alias="X-Admin-Secret"),
    db: AsyncSession = Depends(get_db),
):
    expected = os.getenv("ADMIN_SECRET", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Admin secret not configured on server. Set ADMIN_SECRET env var.")
    if not secrets.compare_digest(admin_secret, expected):
        raise HTTPException(status_code=403, detail="Invalid admin secret")
    if tier not in TIERS:
        raise HTTPException(status_code=400, detail=f"Invalid tier. Choose: {list(TIERS.keys())}")

    raw_key = "cd_" + secrets.token_urlsafe(32)
    key_hash = _hash_key(raw_key)

    await db.execute(
        text("""
            INSERT INTO b2b_api_keys (customer_name, tier, key_hash, active, created_at)
            VALUES (:name, :tier, :hash, true, NOW())
        """),
        {"name": customer_name, "tier": tier, "hash": key_hash}
    )
    await db.commit()

    logger.info(f"Created B2B API key for {customer_name} (tier={tier})")
    return {
        "customer": customer_name,
        "tier": tier,
        "api_key": raw_key,
        "warning": "Store this key securely. It will not be shown again.",
    }
