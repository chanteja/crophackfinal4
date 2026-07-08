"""
twin/temporal/store.py — the bitemporal temporal database.

Two time axes, kept independent:

  • valid_time        when a fact is true in the world
  • transaction_time  when the twin recorded it (ingest_time / recorded_at)

Storing both is what makes the twin auditable and replayable. The signature
query is ``events_as_known_at`` — "give me every event that was **valid** up to
V, using only what we had **ingested** by K" — which lets us reconstruct exactly
the state a decision saw, even after late/corrected data has since arrived.

In-memory implementation here (tested, single-node); ``twin/temporal/postgres``
mirrors it onto bitemporal tables with no interface change.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from twin.events import TwinEvent


@dataclass
class StateSnapshotRecord:
    farm_id: str
    as_of: float                 # valid_time of the snapshot
    recorded_at: float           # transaction_time
    version: int
    data: dict[str, Any]         # TwinState.snapshot_dict()


class TemporalStore:
    def __init__(self) -> None:
        self._events: list[TwinEvent] = []
        self._snapshots: list[StateSnapshotRecord] = []

    # ── writes ────────────────────────────────────────────────────────────
    def append_event(self, ev: TwinEvent) -> None:
        self._events.append(ev)

    def save_snapshot(self, state) -> StateSnapshotRecord:
        rec = StateSnapshotRecord(farm_id=state.farm_id, as_of=state.as_of,
                                  recorded_at=time.time(), version=state.version,
                                  data=state.snapshot_dict())
        self._snapshots.append(rec)
        return rec

    # ── temporal reads ────────────────────────────────────────────────────
    def events(self, farm_id: str, *, valid_from: float = 0.0,
               valid_to: Optional[float] = None,
               known_at: Optional[float] = None) -> list[TwinEvent]:
        """Events for a farm, filtered on BOTH time axes, ordered by valid_time."""
        vt = valid_to if valid_to is not None else float("inf")
        kt = known_at if known_at is not None else float("inf")
        rows = [e for e in self._events
                if e.farm_id == farm_id
                and valid_from <= e.valid_time <= vt
                and e.ingest_time <= kt]
        return sorted(rows, key=lambda e: (e.valid_time, e.ingest_time))

    def events_as_known_at(self, farm_id: str, valid_to: float,
                           known_at: float) -> list[TwinEvent]:
        """Bitemporal reconstruction set: valid ≤ valid_to, ingested ≤ known_at."""
        return self.events(farm_id, valid_to=valid_to, known_at=known_at)

    def latest_snapshot(self, farm_id: str, *, as_of: Optional[float] = None,
                        known_at: Optional[float] = None
                        ) -> Optional[StateSnapshotRecord]:
        at = as_of if as_of is not None else float("inf")
        kt = known_at if known_at is not None else float("inf")
        rows = [s for s in self._snapshots
                if s.farm_id == farm_id and s.as_of <= at and s.recorded_at <= kt]
        return max(rows, key=lambda s: (s.as_of, s.recorded_at)) if rows else None

    def snapshots(self, farm_id: str) -> list[StateSnapshotRecord]:
        return sorted((s for s in self._snapshots if s.farm_id == farm_id),
                      key=lambda s: s.as_of)

    def all_farms(self) -> list[str]:
        return sorted({e.farm_id for e in self._events}
                      | {s.farm_id for s in self._snapshots})
