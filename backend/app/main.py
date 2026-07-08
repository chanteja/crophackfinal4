"""
backend/app/main.py — CropDoctor V18 FastAPI Application

V18 changes over V17:
  - All 15 audit bugs fixed (see CHANGES_V18.md).
  - APScheduler removed — Celery Beat is the single scheduler. Eliminates
    double execution of weather/market refresh jobs.
  - ivr_streaming and b2b routers now registered in api/v1/__init__.py.
  - Version string corrected to 18.0.0.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from backend.app.core.config import settings
from backend.app.core.database import init_db, close_redis, get_redis
from backend.app.core.limiter import limiter
from backend.app.api.v1 import router as api_v1_router
from backend.app.api.v1.endpoints.dashboard_ws import router as ws_router

logger = logging.getLogger("cropdoctor.main")


async def _prewarm_redis_pool():
    """Pre-warm Redis connection pool to eliminate cold-start latency spike."""
    try:
        redis = await get_redis()
        if redis:
            await redis.ping()
        logger.info("Redis session pool pre-warmed")
    except Exception as exc:
        logger.warning(f"Redis pre-warm failed: {exc}")


async def _create_event_consumer_groups():
    """Create Redis Streams consumer groups for event bus. Safe to call repeatedly."""
    try:
        from backend.app.core.events import ensure_consumer_groups
        redis = await get_redis()
        if redis:
            await ensure_consumer_groups(redis)
        logger.info("Event bus consumer groups ready")
    except Exception as exc:
        logger.warning(f"Event consumer group setup failed: {exc}")


async def _prerender_ivr_prompts():
    """
    Pre-render all static IVR TTS prompts to CDN MP3 URLs.
    Exotel <Play> requires HTTPS URL to audio file, not inline text.
    """
    try:
        from engines.voice.tts_cache import prerender_all_prompts
        redis = await get_redis()
        try:
            from backend.app.services.storage_service import storage_service
            sc = storage_service
        except Exception:
            logger.warning("Storage service unavailable — TTS pre-render skipped (on-demand fallback active)")
            return
        await prerender_all_prompts(redis, sc)
    except Exception as exc:
        logger.warning(f"TTS pre-render failed: {exc} — on-demand synthesis will be used")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ──────────────────────────────────────────────
    await init_db()          # verifies DB + initialises Redis
    # NOTE: APScheduler removed in V18. All scheduled tasks run via Celery Beat.
    # Run: docker-compose up celery-beat celery-worker

    # V15+: pre-warm infrastructure (non-blocking background tasks)
    await _prewarm_redis_pool()
    await _create_event_consumer_groups()
    asyncio.create_task(_prerender_ivr_prompts())

    # Print all registered routes
    for r in app.routes:
        print(f"Registered Route: {getattr(r, 'path', '')} (name={getattr(r, 'name', '')})", flush=True)

    logger.info("CropDoctor V18 started — streaming IVR + ONNX vision + B2B heatmap API ready")
    yield
    # ── Shutdown ─────────────────────────────────────────────
    await close_redis()
    logger.info("CropDoctor V18 shutdown complete")


app = FastAPI(
    title="CropDoctor V18",
    description=(
        "Voice-first agricultural AI with streaming IVR (Twilio Media Streams), "
        "Telugu/Hindi/Marathi/Punjabi STT (Sarvam AI), "
        "crop disease ONNX vision diagnosis, water advisory, market prices, weather alerts, "
        "B2B disease heatmap API, and real-time dashboard. "
        "Designed for low-literacy farmers on basic mobile phones."
    ),
    version="18.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# V31: Enterprise control-plane middleware (ADDITIVE, non-breaking).
# Existing endpoints pass through untouched (no API key => passthrough; webhooks
# and telephony exempt); it only enforces authn/rate-limit/quotas for requests
# that opt in via X-API-Key or the /api/v1/enterprise prefix. Guarded so a
# failure here can never prevent the app from starting.
try:
    from enterprise.api.deps import get_platform as _get_enterprise_platform
    from enterprise.middleware import build_middleware as _build_enterprise_mw
    app.add_middleware(_build_enterprise_mw(_get_enterprise_platform()))
    logger.info("Enterprise middleware enabled (additive, passthrough by default)")
except Exception as _exc:  # pragma: no cover
    logger.warning(f"Enterprise middleware not enabled: {_exc}")

app.include_router(api_v1_router, prefix="/api/v1")
app.include_router(ws_router)   # V15: WebSocket event stream for dashboard


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "version": "18.0.0",
        "channels": ["pstn", "whatsapp", "telegram"],
        "ivr": "streaming-twilio-primary|dtmf-exotel-fallback",
        "stt": "sarvam-primary|azure-secondary|whisper-tertiary",
        "event_bus": "redis-streams",
        "scheduler": "celery-beat",
    }
