"""
twin/api/deps.py — process-singleton DigitalTwin provider.

One warm twin per worker. Hydrates the temporal store from Postgres on first use
and rebuilds live farm state by replaying the recent event window. Best-effort
persistence mirrors each ingested event + snapshot back to Postgres. If the DB
is down the twin still runs fully in memory.
"""

from __future__ import annotations

import logging

from twin.service import DigitalTwin

logger = logging.getLogger("twin.api.deps")

_TWIN: DigitalTwin | None = None
_HYDRATED = False


def get_twin() -> DigitalTwin:
    global _TWIN
    if _TWIN is None:
        _TWIN = DigitalTwin()
        logger.info("DigitalTwin initialised")
    return _TWIN


async def ensure_hydrated() -> None:
    global _HYDRATED
    if _HYDRATED:
        return
    try:
        from backend.app.core.database import AsyncSessionLocal
        from twin.temporal import postgres as pg
        t = get_twin()
        async with AsyncSessionLocal() as db:
            await pg.hydrate(t.store, db)
        # rebuild live states from the replayed event log
        for farm_id in t.store.all_farms():
            t.register_farm(farm_id)
            r = t.replay_engine.reconstruct(t._live[farm_id], valid_to=float("inf"))
            t._live[farm_id] = r.state
    except Exception as exc:  # pragma: no cover
        logger.warning("twin hydrate skipped (non-fatal): %s", exc)
    _HYDRATED = True


async def persist_event(event) -> None:
    try:
        from backend.app.core.database import AsyncSessionLocal
        from twin.temporal import postgres as pg
        async with AsyncSessionLocal() as db:
            await pg.persist_event(db, event)
    except Exception as exc:  # pragma: no cover
        logger.warning("twin persist_event skipped: %s", exc)
