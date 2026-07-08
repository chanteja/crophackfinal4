"""
resilience/disaster_recovery.py — snapshots, restore, RTO/RPO.

Disaster recovery for platform state: periodic snapshots (backups) of any
serialisable state, point-in-time restore, and tracking of the two numbers that
define a DR posture — RPO (max data-loss window = time since last backup) and RTO
(time to restore). Backups rotate to a retention limit.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class Snapshot:
    id: str
    created_at: float
    data: Any
    label: str = ""


class DisasterRecovery:
    def __init__(self, *, retention: int = 10, clock=time.time) -> None:
        self.retention = retention
        self._clock = clock
        self._snapshots: list[Snapshot] = []
        self._last_backup = 0.0

    def snapshot(self, state_provider: Callable[[], Any], *, label: str = "") -> Snapshot:
        snap = Snapshot(id=f"snap-{len(self._snapshots)+1}", created_at=self._clock(),
                        data=state_provider(), label=label)
        self._snapshots.append(snap)
        self._last_backup = snap.created_at
        if len(self._snapshots) > self.retention:
            self._snapshots = self._snapshots[-self.retention:]
        return snap

    def latest(self) -> Optional[Snapshot]:
        return self._snapshots[-1] if self._snapshots else None

    def restore(self, restore_fn: Callable[[Any], None],
                snapshot_id: Optional[str] = None) -> dict[str, Any]:
        snap = (next((s for s in self._snapshots if s.id == snapshot_id), None)
                if snapshot_id else self.latest())
        if snap is None:
            return {"restored": False, "reason": "no snapshot available"}
        t0 = self._clock()
        restore_fn(snap.data)
        return {"restored": True, "snapshot_id": snap.id,
                "rto_s": round(self._clock() - t0, 4),
                "data_age_s": round(self._clock() - snap.created_at, 4)}

    def rpo_seconds(self, *, now: Optional[float] = None) -> float:
        now = now if now is not None else self._clock()
        return round(now - self._last_backup, 2) if self._last_backup else float("inf")

    def status(self) -> dict[str, Any]:
        return {"snapshots": len(self._snapshots),
                "last_backup_age_s": self.rpo_seconds(),
                "retention": self.retention}
