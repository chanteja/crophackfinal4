"""
agrilearn/api/deps.py — process-singleton LearningPlatform provider.

One warm platform per worker backs both serving and learning. It hydrates from
Postgres on first use (best-effort) and exposes a helper to persist mutated
state after writes. If the DB is unavailable the platform still works fully in
memory — the flywheel degrades to single-process durability, never to failure.
"""

from __future__ import annotations

import logging

from agrilearn.service import LearningPlatform

logger = logging.getLogger("agrilearn.api.deps")

_PLATFORM: LearningPlatform | None = None
_HYDRATED = False


def get_platform() -> LearningPlatform:
    global _PLATFORM
    if _PLATFORM is None:
        _PLATFORM = LearningPlatform()
        logger.info("LearningPlatform initialised (dim=%s)", _PLATFORM.dim)
    return _PLATFORM


async def ensure_hydrated() -> None:
    """Load durable learner state from Postgres once per process (best-effort)."""
    global _HYDRATED
    if _HYDRATED:
        return
    try:
        from backend.app.core.database import AsyncSessionLocal
        from agrilearn.repositories import postgres as pg
        p = get_platform()
        async with AsyncSessionLocal() as db:
            await pg.hydrate(p.repo, db)
        p.kg.seed()  # ensure seed edges exist alongside hydrated ones
    except Exception as exc:  # pragma: no cover
        logger.warning("agrilearn hydrate skipped (non-fatal): %s", exc)
    _HYDRATED = True


async def persist() -> None:
    """Flush mutated learner state back to Postgres (best-effort)."""
    try:
        from backend.app.core.database import AsyncSessionLocal
        from agrilearn.repositories import postgres as pg
        p = get_platform()
        async with AsyncSessionLocal() as db:
            await pg.flush(p.repo, db)
    except Exception as exc:  # pragma: no cover
        logger.warning("agrilearn persist skipped (non-fatal): %s", exc)
