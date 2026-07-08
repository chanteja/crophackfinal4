"""
app/api/v1/endpoints/market.py
─────────────────────────────────────────────────────────────────
FIX: This router was MISSING from the original codebase.
     GET /api/v1/market/prices was a 404 for every frontend request.

Routes:
  GET  /api/v1/market/prices          → Live mandi prices (geo-aware)
  GET  /api/v1/market/msp             → Government MSP table
  GET  /api/v1/market/prices/{crop}   → Single crop price history
"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from backend.app.services.market_service import market_service, MSP_2024_25

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/prices")
async def get_market_prices(
    state:     Optional[str]   = Query(None, description="Indian state name, e.g. 'Punjab'"),
    commodity: Optional[str]   = Query(None, description="Crop name, e.g. 'Wheat'"),
    lat:       Optional[float] = Query(None, description="Farm latitude — auto-detects state"),
    lng:       Optional[float] = Query(None, description="Farm longitude — auto-detects state"),
):
    """
    Fetch live APMC mandi prices from Agmarknet.

    - Pass state= for explicit region filtering.
    - Pass lat= & lng= to auto-detect state from GPS coordinates.
    - Returns modal price, min/max range, MSP comparison, and trend.
    - Results are Redis-cached for 6 hours to avoid API rate limits.
    """
    try:
        prices = await market_service.get_prices_by_state(
            state=state,
            commodity=commodity,
            lat=lat,
            lng=lng,
        )
        return prices
    except Exception as e:
        logger.exception("Market price fetch failed")
        raise HTTPException(status_code=500, detail="Could not fetch market prices. Please try again.")


@router.get("/msp")
async def get_msp():
    """
    Return the full Government Minimum Support Price (MSP) table.
    Updated annually post-CCEA announcement.
    All prices are ₹ per quintal.
    """
    return MSP_2024_25


@router.get("/prices/{commodity}")
async def get_commodity_prices(
    commodity: str,
    state:     Optional[str]   = Query(None),
    lat:       Optional[float] = Query(None),
    lng:       Optional[float] = Query(None),
):
    """Fetch prices for a single commodity across all available mandis."""
    try:
        prices = await market_service.get_prices_by_state(
            state=state,
            commodity=commodity,
            lat=lat,
            lng=lng,
        )
        if not prices:
            raise HTTPException(
                status_code=404,
                detail=f"No price data found for '{commodity}'. Check the commodity name."
            )
        return prices
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Price fetch failed for {commodity}")
        raise HTTPException(status_code=500, detail="Could not fetch price data.")
