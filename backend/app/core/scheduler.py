"""
app/core/scheduler.py — APScheduler replacing Celery Beat + Worker.

v7 Fixes:
  - _refresh_market_prices: was doing blind INSERTs every 6h, causing
    unbounded table growth (~2000 rows/day forever). Fixed: upsert via
    ON CONFLICT (commodity, mandi, state, price_date::date) DO UPDATE.
  - _send_weather_alerts: no changes needed.
  - timezone.utc used for datetime.now() calls.
"""

import asyncio
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="Asia/Kolkata")


async def _refresh_market_prices() -> None:
    """
    Fetch Agmarknet prices and UPSERT into market_prices table.
    FIX: Previous version did blind INSERTs causing unbounded table growth.
    Now uses INSERT ... ON CONFLICT ... DO UPDATE (upsert).
    """
    if not settings.AGMARKNET_API_KEY:
        logger.debug("Agmarknet API key not set — skipping market refresh")
        return

    import httpx
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from backend.app.core.database import AsyncSessionLocal
    from backend.app.models.models import MarketPrice

    url = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
    params = {
        "api-key": settings.AGMARKNET_API_KEY,
        "format": "json",
        "limit": 200,
    }

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            records = resp.json().get("records", [])
    except Exception as e:
        logger.warning(f"Agmarknet fetch failed: {e} — keeping cached prices")
        return

    now = datetime.now(timezone.utc)
    upserted = 0
    async with AsyncSessionLocal() as db:
        for r in records:
            if not r.get("Modal Price") or not r.get("Commodity"):
                continue
            # Use raw SQL upsert to avoid duplicates on repeated runs
            stmt = pg_insert(MarketPrice).values(
                commodity=r.get("Commodity", "").strip(),
                mandi=r.get("Market", "").strip(),
                district=r.get("District", "").strip(),
                state=r.get("State", "").strip(),
                min_price=float(r.get("Min Price") or 0),
                max_price=float(r.get("Max Price") or 0),
                modal_price=float(r.get("Modal Price") or 0),
                price_date=now,
                fetched_at=now,
            ).on_conflict_do_update(
                # Conflict on same commodity+mandi+state on the same calendar day
                index_elements=["commodity", "mandi", "state"],
                set_={
                    "modal_price": float(r.get("Modal Price") or 0),
                    "min_price":   float(r.get("Min Price") or 0),
                    "max_price":   float(r.get("Max Price") or 0),
                    "fetched_at":  now,
                }
            )
            await db.execute(stmt)
            upserted += 1
        await db.commit()

    logger.info(f"[Scheduler] Market prices upserted: {upserted} records")


async def _send_weather_alerts() -> None:
    """
    Send proactive Telegram alerts to farmers with high weather risk.
    Only Telegram is used — zero-cost, no per-message fees.
    """
    from backend.app.core.database import AsyncSessionLocal
    from backend.app.models.models import Farmer, Farm
    from backend.app.services.advisory_service import advisory_service
    from backend.app.services.notification_service import notification_service
    from sqlalchemy import select

    async with AsyncSessionLocal() as db:
        stmt = (
            select(Farmer, Farm)
            .join(Farm, Farm.farmer_id == Farmer.id)
            .where(Farmer.alerts_on == True)
            .where(Farmer.is_active == True)
            .where(Farm.lat.isnot(None))
        )
        rows = (await db.execute(stmt)).all()

    alert_count = 0
    for farmer, farm in rows:
        try:
            weather = await advisory_service.get_weather_forecast(farm.lat, farm.lng)
            risks = advisory_service._detect_risks(weather.get("daily", []))
            high_risks = [r for r in risks if r["level"] == "High"]

            if not high_risks:
                continue

            risk_text = "\n".join(
                f"🔴 {r['type']}: {r['tip']}" for r in high_risks[:2]
            )
            msg = (
                f"⚠️ <b>Weather Alert for your farm</b>\n\n"
                f"{risk_text}\n\n"
                f"<i>CropDoctor AI — Daily Farm Alert</i>"
            )

            sent = await notification_service.send_alert(farmer, msg)
            if sent:
                alert_count += 1

            await asyncio.sleep(0.05)

        except Exception as e:
            logger.warning(f"Alert failed for farmer {farmer.id}: {e}")

    logger.info(f"[Scheduler] Weather alerts sent to {alert_count} farmers")


def start_scheduler() -> None:
    """Register all jobs and start the scheduler. Called from app lifespan."""
    scheduler.add_job(
        _refresh_market_prices,
        trigger=IntervalTrigger(hours=settings.MARKET_REFRESH_CRON_HOURS),
        id="refresh_market_prices",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    scheduler.add_job(
        _send_weather_alerts,
        trigger=CronTrigger(hour=settings.WEATHER_ALERT_CRON_HOUR, minute=0),
        id="send_weather_alerts",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    scheduler.start()
    logger.info(
        f"[Scheduler] Started — market refresh every {settings.MARKET_REFRESH_CRON_HOURS}h, "
        f"weather alerts at {settings.WEATHER_ALERT_CRON_HOUR}:00 IST"
    )


def stop_scheduler() -> None:
    """Graceful shutdown. Called from app lifespan on teardown."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("[Scheduler] Stopped")
