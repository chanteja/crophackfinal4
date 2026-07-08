"""
twin/sync/reducers.py — per-source folds: event → channel mutations.

Each reducer knows how one signal source touches the twin. Sensor-style sources
that overlap an existing channel (soil moisture) are *fused* (inverse-variance,
staleness-decayed) rather than overwritten, so two disagreeing sensors and the
physics prior are reconciled — this is the "state synchronisation" contract.
"""

from __future__ import annotations

import time
from typing import Optional

from intelligence import observation as obs_layer
from intelligence import physics
from intelligence.state import Observation, Source
from twin.events import SourceKind, TwinEvent
from twin.state import TwinState

# per-source base sigma for a fresh reading (uncertainty of the instrument)
_SIGMA = {"soil_moisture_pct": 4.0, "ndvi": 0.04, "temp_c": 1.0,
          "forecast_rain_mm": 3.0, "rain_prob_pct": 8.0}


def _fuse_into(state: TwinState, name: str, value: float, *, sigma: float,
               source: str, t: float) -> None:
    """Inverse-variance fuse a new reading with the current (decayed) channel."""
    prior = state.channel(name)
    if prior is None or prior.age_h(t) > 48.0:      # stale prior → just take reading
        state.set(name, value, sigma=sigma, source=source, t=t)
        return
    # decay the prior's quality by age; fuse via the shared observation fuser
    prior_q = max(0.05, 0.9 * (2.0 ** (-prior.age_h(t) / 24.0)))
    o_prior = Observation(Source.DEFAULT_PRIOR, name, prior.value, timestamp=t,
                          quality=prior_q, uncertainty=max(prior.sigma, 1e-3))
    o_new = Observation(Source.SENSOR, name, value, timestamp=t, quality=0.9,
                        uncertainty=max(sigma, 1e-3))
    fused = obs_layer.fuse([o_prior, o_new])
    if fused:
        v, sg, _ = fused
        state.set(name, round(v, 4), sigma=round(sg, 4), source=f"fuse({source})", t=t)


def reduce_weather(state: TwinState, ev: TwinEvent) -> None:
    t = ev.valid_time
    for key in ("temp_c", "tmax_c", "tmin_c", "rain_prob_pct", "forecast_rain_mm",
                "humidity_pct"):
        if key in ev.payload:
            state.set(key, float(ev.payload[key]), sigma=_SIGMA.get(key, 0.0),
                      source=ev.source_id, t=t)


def reduce_satellite(state: TwinState, ev: TwinEvent) -> None:
    ndvi = float(ev.payload["ndvi"])
    cloud = float(ev.payload.get("cloud_frac", 0.0))
    # cloudy pixels → wider uncertainty (or reject if fully clouded)
    if cloud >= 0.85:
        return
    sigma = _SIGMA["ndvi"] * (1.0 + 2.0 * cloud)
    _fuse_into(state, "ndvi", ndvi, sigma=sigma, source=ev.source_id, t=ev.valid_time)


def reduce_soil_sensor(state: TwinState, ev: TwinEvent) -> None:
    _fuse_into(state, "soil_moisture_pct", float(ev.payload["soil_moisture_pct"]),
               sigma=_SIGMA["soil_moisture_pct"], source=ev.source_id, t=ev.valid_time)
    if "soil_temp_c" in ev.payload:
        state.set("soil_temp_c", float(ev.payload["soil_temp_c"]), source=ev.source_id,
                  t=ev.valid_time)


def reduce_market(state: TwinState, ev: TwinEvent) -> None:
    state.set("market_price", float(ev.payload["modal_price"]), source=ev.source_id,
              t=ev.valid_time, meta={"commodity": ev.payload.get("commodity")})


def reduce_irrigation(state: TwinState, ev: TwinEvent) -> None:
    litres = float(ev.payload["litres"])
    method = ev.payload.get("method", state.irrigation_method)
    state.irrigation_method = method
    state.cumulative_irrigation_l += litres
    state.last_irrigation_time = ev.valid_time
    # apply water to soil moisture via the shared physics water balance
    moisture = state.get("soil_moisture_pct", 55.0)
    gross_mm = litres / (physics.LITRES_PER_MM_PER_ACRE * max(state.land_acres, 0.1))
    new_moisture = physics.water_balance_step(
        moisture, state.crop, state.growth_stage, state.soil_type,
        et0=0.0, rain_mm=0.0, irrigation_mm=gross_mm)
    state.set("soil_moisture_pct", round(new_moisture, 3),
              sigma=max(3.0, (state.channel("soil_moisture_pct").sigma
                              if state.channel("soil_moisture_pct") else 4.0)),
              source=f"irrigation({method})", t=ev.valid_time)


def reduce_farmer_action(state: TwinState, ev: TwinEvent) -> None:
    action = ev.payload.get("action", "")
    detail = ev.payload.get("detail", {})
    state.actions.append({"action": action, "detail": detail, "t": ev.valid_time})
    state.version += 1
    # an irrigation action reported by the farmer folds through the irrigation path
    if action in ("irrigate", "irrigated") and detail.get("litres"):
        reduce_irrigation(state, TwinEvent(
            state.farm_id, SourceKind.IRRIGATION,
            {"litres": detail["litres"], "method": detail.get("method",
                                                              state.irrigation_method)},
            valid_time=ev.valid_time, source_id="farmer"))


def reduce_disease(state: TwinState, ev: TwinEvent) -> None:
    if "probs" in ev.payload and ev.payload["probs"]:
        # fuse belief: measurement replaces prior belief (vision is high-trust)
        state.disease_probs = dict(ev.payload["probs"])
    if "severity" in ev.payload:
        state.set("disease_severity", float(ev.payload["severity"]),
                  source=ev.source_id, t=ev.valid_time,
                  meta={"disease": ev.payload.get("disease")})
    elif "disease" in ev.payload and "disease_severity" not in state.channels:
        state.set("disease_severity", 0.05, source=ev.source_id, t=ev.valid_time,
                  meta={"disease": ev.payload.get("disease")})


REDUCERS = {
    SourceKind.WEATHER: reduce_weather,
    SourceKind.SATELLITE: reduce_satellite,
    SourceKind.SOIL_SENSOR: reduce_soil_sensor,
    SourceKind.MARKET: reduce_market,
    SourceKind.IRRIGATION: reduce_irrigation,
    SourceKind.FARMER_ACTION: reduce_farmer_action,
    SourceKind.DISEASE: reduce_disease,
}
