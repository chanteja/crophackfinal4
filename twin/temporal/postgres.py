"""
twin/temporal/postgres.py — durability bridge for the bitemporal store.

The in-memory ``TemporalStore`` is the hot serving path; this mirrors events and
snapshots to Postgres so the twin survives restarts and shares state across
workers. ``hydrate`` reloads a recent window of events (the live state is then
reconstructed by replay on first access). All best-effort — never raises into a
request.
"""

from __future__ import annotations

import logging
import time
import uuid as uuidlib

from twin.events import SourceKind, TwinEvent
from twin.temporal.store import StateSnapshotRecord, TemporalStore

logger = logging.getLogger("twin.temporal.postgres")


async def persist_event(session, ev: TwinEvent) -> None:
    from backend.app.models.models import TwinEventRow
    session.add(TwinEventRow(id=uuidlib.uuid4(), farm_id=ev.farm_id,
                             kind=ev.kind.value, payload=ev.payload,
                             valid_time=ev.valid_time, ingest_time=ev.ingest_time,
                             source_id=ev.source_id))
    await session.commit()


async def persist_snapshot(session, rec: StateSnapshotRecord) -> None:
    from backend.app.models.models import TwinStateSnapshotRow
    session.add(TwinStateSnapshotRow(id=uuidlib.uuid4(), farm_id=rec.farm_id,
                                     as_of=rec.as_of, recorded_at=rec.recorded_at,
                                     version=rec.version, data=rec.data))
    await session.commit()


async def hydrate(store: TemporalStore, session, *, since_days: float = 120.0) -> int:
    """Reload a recent window of twin events into the in-memory store."""
    from sqlalchemy import select
    from backend.app.models.models import TwinEventRow
    cutoff = time.time() - since_days * 86400.0
    n = 0
    for row in (await session.execute(
            select(TwinEventRow).where(TwinEventRow.valid_time >= cutoff))).scalars():
        store.append_event(TwinEvent(
            farm_id=row.farm_id, kind=SourceKind(row.kind), payload=row.payload or {},
            valid_time=row.valid_time, ingest_time=row.ingest_time,
            source_id=row.source_id or "", id=str(row.id)))
        n += 1
    logger.info("twin hydrate: %d events", n)
    return n
