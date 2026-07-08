"""
app/core/database.py — Async DB engine, session factory, Redis client.

V13 Fixes:
  - CRITICAL: Added init_db() — was imported in main.py but never defined,
    causing ImportError on every startup.
  - Redis client now lazily initialized in init_db(); close_redis() added
    for clean shutdown.
  - Pool settings retained; Python <3.10 Optional[Redis] union kept.
"""

import logging
from typing import AsyncGenerator, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from redis.asyncio import Redis, from_url

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

# ── SQLAlchemy async engine ────────────────────────────────────
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    pool_recycle=3600,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session; rollback on error."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Redis async client ─────────────────────────────────────────
redis_client: Optional[Redis] = None


async def init_redis() -> None:
    """Initialize the Redis connection pool."""
    global redis_client
    try:
        redis_client = from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            max_connections=20,
        )
        await redis_client.ping()
        logger.info("✅ Redis connection established")
    except Exception as e:
        logger.warning(f"⚠️  Redis unavailable: {e} — caching disabled")
        redis_client = None


async def get_redis() -> Optional[Redis]:
    """
    Return the shared Redis client.

    V16 FIX: This function was referenced in main.py, events.py, and dashboard_ws.py
    but never defined in database.py — causing ImportError / AttributeError crashes
    on every startup pre-warm, event publish, and WebSocket connection.
    """
    return redis_client


async def close_redis() -> None:
    """Close Redis connection pool on app shutdown."""
    global redis_client
    if redis_client:
        await redis_client.aclose()
        redis_client = None


async def init_db() -> None:
    """
    Verify DB connectivity on startup, then initialize Redis.
    Called from app lifespan. Tables are managed via Alembic migrations.
    """
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("✅ Database connection verified")
    except Exception as e:
        logger.error(f"❌ Database unreachable on startup: {e} — proceeding in degraded state")
        # Do not raise here to prevent crashing the Vercel serverless function invocation.

    await init_redis()
