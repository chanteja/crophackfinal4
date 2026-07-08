"""
twin/replay/replay.py — scenario replay (time-travel + counterfactuals).

Because state is a deterministic fold of an ordered event log, we can:

  • REPLAY   reconstruct the exact state at any past instant by re-folding the
             events that were valid (and, bitemporally, known) by then; and
  • COUNTERFACTUAL  re-fold a *modified* event stream — drop events, edit their
             payloads, or inject new ones ("what if it had rained 20mm on day 3",
             "what if the farmer had irrigated") — and measure the divergence
             from what actually happened.

This turns the twin into an experiment platform: every past decision can be
re-examined against alternate histories, using the same synchroniser that runs
in production (no separate simulation code path to drift out of sync).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from twin.events import TwinEvent
from twin.state import TwinState
from twin.sync.synchronizer import StateSynchronizer


def _fresh(template: TwinState) -> TwinState:
    """A blank state carrying only the farm's static attributes."""
    return TwinState(farm_id=template.farm_id, crop=template.crop,
                     soil_type=template.soil_type,
                     irrigation_method=template.irrigation_method,
                     land_acres=template.land_acres, lat=template.lat,
                     lng=template.lng, district=template.district,
                     planting_time=template.planting_time)


@dataclass
class ReplayResult:
    state: TwinState
    n_events: int
    divergence: dict[str, float] = field(default_factory=dict)


class ScenarioReplay:
    def __init__(self, store, *, synchronizer: Optional[StateSynchronizer] = None) -> None:
        self.store = store
        self.sync = synchronizer or StateSynchronizer(out_of_order_guard=False)

    # ── historical reconstruction ─────────────────────────────────────────
    def reconstruct(self, template: TwinState, *, valid_to: float,
                    known_at: Optional[float] = None) -> ReplayResult:
        events = self.store.events(template.farm_id, valid_to=valid_to,
                                   known_at=known_at)
        state = _fresh(template)
        for ev in events:
            self.sync.apply(state, ev)
        return ReplayResult(state=state, n_events=len(events))

    # ── counterfactual replay ─────────────────────────────────────────────
    def counterfactual(self, template: TwinState, *, valid_to: float,
                       inject: Optional[list[TwinEvent]] = None,
                       transform: Optional[Callable[[TwinEvent], Optional[TwinEvent]]] = None,
                       known_at: Optional[float] = None) -> ReplayResult:
        """Replay with a modified event stream and report divergence vs actual.

        ``transform(event) -> event | None`` edits or drops each historical event;
        ``inject`` adds new events. Both are merged and re-folded in valid-time order.
        """
        actual = self.reconstruct(template, valid_to=valid_to, known_at=known_at)

        events = list(self.store.events(template.farm_id, valid_to=valid_to,
                                        known_at=known_at))
        stream: list[TwinEvent] = []
        for ev in events:
            new = transform(ev) if transform else ev
            if new is not None:
                stream.append(new)
        if inject:
            stream.extend(e for e in inject if e.valid_time <= valid_to)
        stream.sort(key=lambda e: (e.valid_time, e.ingest_time))

        state = _fresh(template)
        for ev in stream:
            self.sync.apply(state, ev)

        divergence = {}
        for name in ("soil_moisture_pct", "crop_stress", "expected_yield_frac",
                     "disease_severity"):
            a, c = actual.state.get(name), state.get(name)
            if a is not None and c is not None:
                divergence[name] = round(c - a, 4)
        return ReplayResult(state=state, n_events=len(stream), divergence=divergence)
