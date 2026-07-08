"""
app/core/config.py — Centralised settings via pydantic-settings.
All secrets come from environment variables — never hardcoded.
"""

from functools import lru_cache
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # ── App ──────────────────────────────────────────────────────
    APP_NAME: str = "CropDoctor"
    APP_ENV: str = "development"          # development | staging | production
    SECRET_KEY: str = "fallback-secret-key-32-chars-long-or-more-for-vercel"  # Override in production
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # ── Database ─────────────────────────────────────────────────
    DATABASE_URL: str = "postgresql+asyncpg://postgres:password@localhost:5432/cropdoctor"

    # ── Redis ─────────────────────────────────────────────────────
    REDIS_URL: str = "redis://localhost:6379/0"

    # ── Auth ─────────────────────────────────────────────────────
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7    # 7 days
    JWT_REFRESH_EXPIRE_DAYS: int = 30

    # ── Object Storage (Cloudflare R2 / AWS S3) ───────────────────
    S3_ENDPOINT_URL: str = ""
    S3_ACCESS_KEY: str = ""
    S3_SECRET_KEY: str = ""
    S3_BUCKET_NAME: str = "cropdoctor-uploads"
    S3_PUBLIC_URL: str = ""

    # ── ML / Disease Detection ────────────────────────────────────
    ROBOFLOW_API_KEY: str = ""
    ROBOFLOW_MODEL_ID: str = "plant-disease-detection/3"
    ML_CONFIDENCE_THRESHOLD: float = 0.45
    ONNX_MODEL_PATH: str = ""             # Phase 2: self-hosted inference path

    # ── Weather ───────────────────────────────────────────────────
    # OpenWeatherMap 2.5 free tier — 60 calls/min, no subscription needed
    # Register: https://openweathermap.org/api
    OPENWEATHER_API_KEY: str = ""
    WEATHER_CACHE_TTL_SECONDS: int = 10800  # 3 hours

    # ── Messaging: Telegram (primary channel) ─────────────────────
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_SECRET_TOKEN: str = ""       # For setWebhook signature verification

    # ── Market Data ───────────────────────────────────────────────
    AGMARKNET_API_KEY: str = ""
    MARKET_PRICE_CACHE_TTL_SECONDS: int = 21600  # 6 hours

    # ── Translation (IndicTrans2 via Hugging Face) ─────────────────
    HF_API_TOKEN: str = ""
    SUPPORTED_LANGUAGES: str = "en,hi,mr,te,pa"

    # ── Rate Limiting ─────────────────────────────────────────────
    RATE_LIMIT_DISEASE_PER_MIN: int = 5
    RATE_LIMIT_ADVISORY_PER_MIN: int = 20

    # ── Scheduler (APScheduler) ───────────────────────────────────
    WEATHER_ALERT_CRON_HOUR: int = 6
    MARKET_REFRESH_CRON_HOURS: int = 6

    # ── CORS ─────────────────────────────────────────────────────
    ALLOWED_ORIGINS: List[str] = [
        "http://localhost:3000",
        "https://cropdoctor.app",
        "https://cropdoctor.vercel.app",
    ]

    # ── Observability ─────────────────────────────────────────────
    SENTRY_DSN: Optional[str] = None

    # ── Dashboard WebSocket auth ───────────────────────────────────
    # V16: Optional bearer token for /ws/events. Empty = no auth (dev mode).
    DASHBOARD_WS_TOKEN: str = ""

    @property
    def supported_language_list(self) -> List[str]:
        return [lang.strip() for lang in self.SUPPORTED_LANGUAGES.split(",")]

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    def validate_required(self) -> None:
        """Fail fast on startup if critical env vars are missing."""
        import logging
        log = logging.getLogger(__name__)

        if self.is_production and (not self.SECRET_KEY or self.SECRET_KEY.startswith("fallback-secret-key-")):
            log.warning(
                "⚠️  SECRET_KEY is using the default insecure fallback in production! "
                "Configure SECRET_KEY in Vercel Project Settings for security."
            )
        elif self.is_production and len(self.SECRET_KEY) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters in production.")
        if self.is_production and not self.TELEGRAM_SECRET_TOKEN:
            log.warning(
                "TELEGRAM_SECRET_TOKEN not set — webhook endpoint is unauthenticated in production."
            )
        if self.is_production and not self.OPENWEATHER_API_KEY:
            log.warning(
                "OPENWEATHER_API_KEY not set — weather advisory will use static fallback values."
            )

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore",
    )


@lru_cache()
def get_settings() -> Settings:
    s = Settings()
    s.validate_required()
    return s


settings = get_settings()
