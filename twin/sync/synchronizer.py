"""
twin/sync/synchronizer.py — the event-driven state synchroniser.

``apply(state, event)`` is the single fold that keeps the twin in lock-step with
reality:

  1. dispatch the event to its source reducer (mutates sensed channels, fusing
     where sources overlap);
  2. advance disease severity from its last update to the event time (continuous
     progression, never a stale label);
  3. re-derive the dependent channels — water deficit, crop stress (physics ⊕
     NDVI), expected yield — so the whole state is internally consistent after
     every single event.

Out-of-order tolerance: a reducer only overwrites a channel if the event is at
least as recent as the channel (``_is_stale`` guard), so a late weather packet
can't clobber a newer reading — the hallmark of correct stream state-sync.
"""

from __future__ import annotations

import time
from typing import Optional

from twin.events import SourceKind, TwinEvent
from twin.state import TwinState
from twin.sync.disease_model import advance_disease
from twin.sync.reducers import REDUCERS

# stage-dependent agronomic targets/thresholds (shared with estimation/simulation)
_TARGET = {"early": 65.0, "mid": 70.0, "late": 55.0}
_THRESHOLD = {"early": 55.0, "mid": 60.0, "late": 45.0}
_EXPECTED_NDVI = {"early": 0.35, "mid": 0.75, "late": 0.55}
_KY = 1.05


class StateSynchronizer:
    def __init__(self, *, out_of_order_guard: bool = True) -> None:
        self.out_of_order_guard = out_of_order_guard

    def apply(self, state: TwinState, ev: TwinEvent) -> TwinState:
        # out-of-order guard for pure sensor overwrites (weather/market/satellite):
        # skip if we already have strictly-newer info in a touched channel.
        if self.out_of_order_guard and self._is_stale(state, ev):
            return state

        reducer = REDUCERS.get(ev.kind)
        if reducer is not None:
            reducer(state, ev)

        self._advance_disease(state, to_t=ev.valid_time)
        self._rederive(state, now=ev.valid_time)
        state.as_of = max(state.as_of, ev.valid_time)
        return state

    # ── out-of-order handling ─────────────────────────────────────────────
    def _is_stale(self, state: TwinState, ev: TwinEvent) -> bool:
        touched = {
            SourceKind.WEATHER: ["temp_c", "rain_prob_pct", "forecast_rain_mm"],
            SourceKind.SATELLITE: ["ndvi"],
            SourceKind.MARKET: ["market_price"],
        }.get(ev.kind, [])
        for name in touched:
            ch = state.channel(name)
            if ch and ch.updated_at > ev.valid_time + 1.0:   # newer info exists
                return True
        return False

    # ── disease progression ───────────────────────────────────────────────
    def _advance_disease(self, state: TwinState, *, to_t: float) -> None:
        ch = state.channel("disease_severity")
        if ch is None:
            return
        s = advance_disease(
            ch.value, from_t=ch.updated_at, to_t=to_t,
            humidity_pct=state.get("humidity_pct", 65.0),
            temp_c=state.get("temp_c", 28.0),
            rain_prob_pct=state.get("rain_prob_pct", 20.0))
        if abs(s - ch.value) > 1e-6 or to_t > ch.updated_at:
            state.set("disease_severity", s, sigma=ch.sigma,
                      source="progression", t=to_t, meta=ch.meta)

    # ── physics re-derivation of dependent channels ───────────────────────
    def _rederive(self, state: TwinState, *, now: float) -> None:
        stage = state.growth_stage
        moisture = state.get("soil_moisture_pct")
        if moisture is not None:
            taw = (physics.AWC_MM_PER_M.get(state.soil_type, 170.0)
                   * physics.ROOT_DEPTH_M.get(stage, 0.5))
            deficit = max(0.0, (_TARGET[stage] - moisture) / 100.0 * taw)
            state.set("water_deficit_mm", round(deficit, 2), source="derive", t=now)

            thr = _THRESHOLD[stage]
            stress_phys = min(1.0, max(0.0, (thr - moisture) / thr * 1.8))
        else:
            stress_phys = None

        # NDVI-implied stress (fresh cloud-free NDVI below stage expectation)
        stress_ndvi = None
        ndvi_ch = state.channel("ndvi")
        if ndvi_ch is not None and ndvi_ch.age_h(now) < 168.0:   # < 7 days
            exp = _EXPECTED_NDVI[stage]
            stress_ndvi = min(1.0, max(0.0, (exp - ndvi_ch.value) / exp))

        stress = _blend(stress_phys, stress_ndvi)
        if stress is not None:
            state.set("crop_stress", round(stress, 4), source="derive", t=now)

            disease_loss = min(0.5, sum(p * 0.35 for p in state.disease_probs.values()))
            sev = state.get("disease_severity", 0.0) or 0.0
            disease_loss = min(0.6, disease_loss + 0.4 * sev)
            water_loss = min(0.6, _KY * stress * 0.5)
            yfrac = max(0.2, 1.0 - water_loss - disease_loss)
            state.set("expected_yield_frac", round(yfrac, 4), source="derive", t=now)


def _blend(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None and b is None:
        return None
    if a is None:
        return b
    if b is None:
        return a
    return 0.6 * a + 0.4 * b


# physics imported at module load (used in _rederive)
from intelligence import physics  # noqa: E402
