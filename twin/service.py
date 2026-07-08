"""
twin/service.py — DigitalTwin composition root.

Single object that owns the live per-farm state cache and wires the synchroniser,
temporal store, timeline, replay, and future simulator together. ``ingest`` is
the one write path:

    event → synchronise live state → append to temporal log → snapshot →
    publish downstream (dashboard/analytics consumers)

Streaming inbound path: a Redis consumer (worker) reads ``twin.events`` and
calls ``ingest`` per message; the in-memory bus does the same synchronously in
tests. Read paths (state, as-of, timeline, replay, counterfactual, simulate) are
pure and side-effect free.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Optional

from twin.bus import EventBus, InMemoryBus
from twin.events import TwinEvent
from twin.replay.replay import ScenarioReplay
from twin.simulation.future import FutureSimulator
from twin.state import TwinState
from twin.sync.synchronizer import StateSynchronizer
from twin.temporal.store import TemporalStore
from twin.timeline.prediction import PredictionTimeline


class DigitalTwin:
    def __init__(self, *, store: Optional[TemporalStore] = None,
                 bus: Optional[EventBus] = None,
                 snapshot_every: int = 1) -> None:
        self.store = store or TemporalStore()
        self.bus = bus or InMemoryBus()
        self.sync = StateSynchronizer()
        self.timeline_engine = PredictionTimeline()
        self.replay_engine = ScenarioReplay(self.store)
        self.future = FutureSimulator()
        self.snapshot_every = snapshot_every
        self._live: dict[str, TwinState] = {}
        self._ingest_count: dict[str, int] = {}

    # ── farm registration ─────────────────────────────────────────────────
    def register_farm(self, farm_id: str, **meta) -> TwinState:
        state = self._live.get(farm_id)
        if state is None:
            state = TwinState(farm_id=farm_id)
            self._live[farm_id] = state
        for k, v in meta.items():
            if hasattr(state, k) and v is not None:
                setattr(state, k, v)
        return state

    def _state(self, farm_id: str) -> TwinState:
        if farm_id not in self._live:
            self.register_farm(farm_id)
        return self._live[farm_id]

    # ── the single write path ─────────────────────────────────────────────
    def ingest(self, event: TwinEvent) -> TwinState:
        state = self._state(event.farm_id)
        self.store.append_event(event)
        self.sync.apply(state, event)
        self._ingest_count[event.farm_id] = self._ingest_count.get(event.farm_id, 0) + 1
        if self._ingest_count[event.farm_id] % self.snapshot_every == 0:
            self.store.save_snapshot(state)
        try:
            self.bus.publish(event)     # fan out to downstream consumers
        except Exception:
            pass
        return state

    # ── reads ─────────────────────────────────────────────────────────────
    def get_state(self, farm_id: str) -> Optional[TwinState]:
        return self._live.get(farm_id)

    def state_as_of(self, farm_id: str, valid_to: float, *,
                    known_at: Optional[float] = None) -> Optional[TwinState]:
        template = self._live.get(farm_id)
        if template is None:
            return None
        return self.replay_engine.reconstruct(template, valid_to=valid_to,
                                               known_at=known_at).state

    def timeline(self, farm_id: str, *, horizon_days: int = 7,
                 assume_irrigation: bool = False) -> list[dict[str, Any]]:
        state = self._live.get(farm_id)
        if state is None:
            return []
        pts = self.timeline_engine.project(state, horizon_days=horizon_days,
                                           assume_irrigation=assume_irrigation)
        return [p.as_dict() for p in pts]

    def replay(self, farm_id: str, *, valid_to: float,
               known_at: Optional[float] = None) -> dict[str, Any]:
        template = self._live.get(farm_id)
        if template is None:
            return {}
        r = self.replay_engine.reconstruct(template, valid_to=valid_to, known_at=known_at)
        return {"n_events": r.n_events, "state": r.state.snapshot_dict()}

    def counterfactual(self, farm_id: str, *, valid_to: float,
                       inject: Optional[list[TwinEvent]] = None,
                       transform: Optional[Callable[[TwinEvent], Optional[TwinEvent]]] = None,
                       known_at: Optional[float] = None) -> dict[str, Any]:
        template = self._live.get(farm_id)
        if template is None:
            return {}
        r = self.replay_engine.counterfactual(template, valid_to=valid_to,
                                              inject=inject, transform=transform,
                                              known_at=known_at)
        return {"n_events": r.n_events, "divergence": r.divergence,
                "state": r.state.snapshot_dict()}

    def simulate_future(self, farm_id: str, *, irrigation_saving_pct: float = 0.0,
                        n_samples: int = 300, seed: Optional[int] = 42
                        ) -> list[dict[str, Any]]:
        state = self._live.get(farm_id)
        if state is None:
            return []
        return self.future.simulate(state, irrigation_saving_pct=irrigation_saving_pct,
                                    n_samples=n_samples, seed=seed)

    def status(self, farm_id: str) -> dict[str, Any]:
        state = self._live.get(farm_id)
        if state is None:
            return {"farm_id": farm_id, "known": False}
        return {"farm_id": farm_id, "known": True, "version": state.version,
                "as_of": state.as_of, "stage": state.growth_stage,
                "channels": {k: round(v.value, 4) for k, v in state.channels.items()},
                "freshness_h": state.freshness(),
                "cumulative_irrigation_l": state.cumulative_irrigation_l,
                "events_logged": len(self.store.events(farm_id))}
