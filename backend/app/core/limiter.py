"""
app/core/limiter.py — Singleton slowapi rate limiter.

Extracted from app/main.py to break the circular import:
  disease.py → app.main (limiter) → disease.py

Usage:
  from backend.app.core.limiter import limiter

  @router.post("/endpoint")
  @limiter.limit("5/minute")
  async def endpoint(request: Request, ...):
      ...
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from backend.app.core.config import settings

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=settings.REDIS_URL,
    default_limits=["200/minute"],
)
