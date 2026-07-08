"""
twin/events.py — the canonical real-time event that drives the twin.

A TwinEvent is *bitemporal by construction*: ``valid_time`` is when the fact is
true in the world (a sensor reading's measurement time), while ``ingest_time``
is when the twin learned about it. Late, out-of-order, and back-dated events are
therefore first-class — essential for satellites (hours late), farmer reports
(days late), and sensor backfills.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any


class SourceKind(str, Enum):
    WEATHER = "weather"
    SATELLITE = "satellite"          # NDVI / vegetation index
    SOIL_SENSOR = "soil_sensor"
    MARKET = "market"
    FARMER_ACTION = "farmer_action"
    IRRIGATION = "irrigation"
    DISEASE = "disease"


@dataclass
class TwinEvent:
    farm_id: str
    kind: SourceKind
    payload: dict[str, Any]
    valid_time: float = field(default_factory=time.time)   # when true in the world
    ingest_time: float = 0.0                               # when the twin learned it
    source_id: str = ""                                    # sensor/satellite/user id
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self):
        # default the transaction-time axis to the valid-time (the common live
        # case: an event is learned when it becomes true). Backfill/late data
        # sets ingest_time explicitly to record real bitemporal lag.
        if not self.ingest_time:
            self.ingest_time = self.valid_time

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["kind"] = self.kind.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "TwinEvent":
        d = dict(d)
        d["kind"] = SourceKind(d["kind"])
        return cls(**d)


# ── typed factory helpers (normalise raw source payloads) ────────────────────

def weather_event(farm_id, *, temp_c=None, tmax_c=None, tmin_c=None,
                  rain_prob_pct=None, forecast_rain_mm=None, humidity_pct=None,
                  valid_time=None, source_id="owm") -> TwinEvent:
    payload = {k: v for k, v in dict(
        temp_c=temp_c, tmax_c=tmax_c, tmin_c=tmin_c, rain_prob_pct=rain_prob_pct,
        forecast_rain_mm=forecast_rain_mm, humidity_pct=humidity_pct).items()
        if v is not None}
    return TwinEvent(farm_id, SourceKind.WEATHER, payload,
                     valid_time=valid_time or time.time(), source_id=source_id)


def satellite_event(farm_id, *, ndvi, cloud_frac=0.0, valid_time=None,
                    source_id="sentinel-2") -> TwinEvent:
    return TwinEvent(farm_id, SourceKind.SATELLITE,
                     {"ndvi": ndvi, "cloud_frac": cloud_frac},
                     valid_time=valid_time or time.time(), source_id=source_id)


def soil_sensor_event(farm_id, *, soil_moisture_pct, soil_temp_c=None,
                      valid_time=None, source_id="sensor-1") -> TwinEvent:
    payload = {"soil_moisture_pct": soil_moisture_pct}
    if soil_temp_c is not None:
        payload["soil_temp_c"] = soil_temp_c
    return TwinEvent(farm_id, SourceKind.SOIL_SENSOR, payload,
                     valid_time=valid_time or time.time(), source_id=source_id)


def market_event(farm_id, *, commodity, modal_price, valid_time=None,
                 source_id="agmarknet") -> TwinEvent:
    return TwinEvent(farm_id, SourceKind.MARKET,
                     {"commodity": commodity, "modal_price": modal_price},
                     valid_time=valid_time or time.time(), source_id=source_id)


def farmer_action_event(farm_id, *, action, detail=None, valid_time=None,
                        source_id="farmer") -> TwinEvent:
    return TwinEvent(farm_id, SourceKind.FARMER_ACTION,
                     {"action": action, "detail": detail or {}},
                     valid_time=valid_time or time.time(), source_id=source_id)


def irrigation_event(farm_id, *, litres, method="Flood", valid_time=None,
                     source_id="farmer") -> TwinEvent:
    return TwinEvent(farm_id, SourceKind.IRRIGATION,
                     {"litres": litres, "method": method},
                     valid_time=valid_time or time.time(), source_id=source_id)


def disease_event(farm_id, *, disease, severity=None, probs=None, valid_time=None,
                  source_id="vision_onnx") -> TwinEvent:
    payload: dict[str, Any] = {"disease": disease}
    if severity is not None:
        payload["severity"] = severity
    if probs is not None:
        payload["probs"] = probs
    return TwinEvent(farm_id, SourceKind.DISEASE, payload,
                     valid_time=valid_time or time.time(), source_id=source_id)
