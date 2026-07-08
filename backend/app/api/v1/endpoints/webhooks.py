"""
app/api/v1/endpoints/webhooks.py — Telegram webhook handler.

Security:
  - Optional X-Telegram-Bot-Api-Secret-Token verification (set during setWebhook).
  - Returns 200 immediately; update processing is fire-and-forget to prevent
    Telegram retry storms on slow ML inference.

Registration:
  curl "https://api.telegram.org/bot<TOKEN>/setWebhook" \
       --data "url=https://your-domain.com/api/v1/webhooks/telegram" \
       --data "secret_token=<TELEGRAM_SECRET_TOKEN>"
"""

import asyncio
import logging

from fastapi import APIRouter, Request, HTTPException

from backend.app.core.config import settings
from backend.app.services.telegram_service import telegram_service

router = APIRouter()
logger = logging.getLogger(__name__)


@router.post("/telegram")
async def telegram_webhook(request: Request):
    """
    Receive and dispatch an incoming Telegram update.

    Telegram sends a POST for every message/callback. The handler is run as a
    background task so this endpoint always returns 200 within milliseconds,
    preventing Telegram from re-delivering the same update.
    """
    if settings.is_production and settings.TELEGRAM_SECRET_TOKEN:
        secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if secret != settings.TELEGRAM_SECRET_TOKEN:
            logger.warning("Telegram webhook: invalid secret token — rejecting")
            raise HTTPException(status_code=403, detail="Invalid secret token")

    try:
        payload = await request.json()
        asyncio.create_task(telegram_service.handle_update(payload))
    except Exception as exc:
        logger.exception(f"Telegram webhook parse error: {exc}")

    return {"ok": True}


@router.get("/health")
async def webhooks_health():
    """Liveness probe for the webhooks sub-router."""
    return {
        "telegram": "configured" if settings.TELEGRAM_BOT_TOKEN else "not configured",
    }
