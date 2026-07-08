"""
tests/test_v23_twin.py — V23 Real-Time Digital Twin test suite.

Pure-logic, no DB / no network. Proves the twin stays synchronised event-by-event
and that every advertised capability works: fusion, out-of-order tolerance,
disease progression, bitemporal time-travel, historical + counterfactual replay,
prediction timeline, and live-seeded future simulation.

Run: pytest tests/test_v23_twin.py -q
"""

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from twin.bus import InMemoryBus
from twin.events import (SourceKind, TwinEvent, disease_event, farmer_action_event,
                         irrigation_event, market_event, satellite_event,
                         soil_sensor_event, weather_event)
from twin.service import DigitalTwin
from twin.state import TwinState
from twin.sync import StateSynchronizer, advance_disease, conducive_index
from twin.sync.disease_model import BASE_RATE
from twin.temporal import TemporalStore

NOW = 1_760_000_000.0     # fixed epoch for determinism
DAY = 86400.0


def _twin(**meta):
    t = DigitalTwin()
    t.register_farm("f1", crop="Rice", soil_type="Loamy", land_acres=2.0,
                    district="Warangal", planting_time=NOW - 45 * DAY, **meta)
    return t


# ── events ───────────────────────────────────────────────────────────────────

def test_event_roundtrip_and_bitemporal_fields():
    e = weather_event("f1", temp_c=30, valid_time=NOW)
    assert e.valid_time == NOW and e.ingest_time >= NOW - 1
    e2 = TwinEvent.from_dict(e.to_dict())
    assert e2.kind == SourceKind.WEATHER and e2.payload == e.payload


# ── synchronisation ──────────────────────────────────────────────────────────

def test_sync_derives_stress_and_yield_from_sensors():
    t = _twin()
    t.ingest(weather_event("f1", temp_c=34, tmax_c=39, tmin_c=27, rain_prob_pct=10,
                           forecast_rain_mm=0, humidity_pct=78, valid_time=NOW))
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=38, valid_time=NOW))
    st = t.get_state("f1")
    assert st.get("crop_stress") > 0.3          # dry → stressed
    assert 0.2 <= st.get("expected_yield_frac") <= 1.0
    assert st.get("water_deficit_mm") > 0


def test_irrigation_raises_moisture_and_cuts_stress():
    t = _twin()
    t.ingest(weather_event("f1", temp_c=34, humidity_pct=60, rain_prob_pct=5,
                           forecast_rain_mm=0, valid_time=NOW))
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=35, valid_time=NOW))
    stress_before = t.get_state("f1").get("crop_stress")
    t.ingest(irrigation_event("f1", litres=int(40 * 4046.86 * 2), valid_time=NOW + 3600))
    st = t.get_state("f1")
    assert st.get("soil_moisture_pct") > 35
    assert st.get("crop_stress") < stress_before
    assert st.cumulative_irrigation_l > 0 and st.last_irrigation_time == NOW + 3600


def test_soil_sensor_fusion_reconciles_two_readings():
    t = _twin()
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=40, valid_time=NOW))
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=50, source_id="sensor-2",
                               valid_time=NOW + 60))
    m = t.get_state("f1").get("soil_moisture_pct")
    assert 40 < m < 50                          # fused, not overwritten
    assert "fuse" in t.get_state("f1").channel("soil_moisture_pct").source


def test_out_of_order_weather_does_not_clobber_newer():
    t = _twin()
    t.ingest(weather_event("f1", temp_c=25, valid_time=NOW))          # newer
    t.ingest(weather_event("f1", temp_c=40, valid_time=NOW - 3 * 3600))  # late/older
    assert t.get_state("f1").get("temp_c") == 25   # stale event ignored


# ── disease progression ──────────────────────────────────────────────────────

def test_conducive_index_higher_when_humid_and_warm():
    hot_humid = conducive_index(humidity_pct=90, temp_c=25, rain_prob_pct=80)
    dry_cool = conducive_index(humidity_pct=40, temp_c=10, rain_prob_pct=5)
    assert hot_humid > dry_cool
    assert 0.0 <= dry_cool <= hot_humid <= 1.0


def test_disease_progresses_under_conducive_weather():
    s0 = 0.05
    s1 = advance_disease(s0, from_t=NOW, to_t=NOW + 5 * DAY, humidity_pct=92,
                         temp_c=25, rain_prob_pct=85)
    assert s1 > s0                                # grows under humid warmth
    flat = advance_disease(s0, from_t=NOW, to_t=NOW + 5 * DAY, humidity_pct=30,
                           temp_c=8, rain_prob_pct=2)
    assert flat < s1                             # barely grows when non-conducive


def test_twin_disease_channel_advances_over_time():
    t = _twin()
    t.ingest(weather_event("f1", temp_c=26, humidity_pct=90, rain_prob_pct=85,
                           valid_time=NOW))
    t.ingest(disease_event("f1", disease="Blast", severity=0.05, probs={"Blast": 0.3},
                           valid_time=NOW))
    s_before = t.get_state("f1").get("disease_severity")
    t.ingest(weather_event("f1", temp_c=26, humidity_pct=92, rain_prob_pct=85,
                           valid_time=NOW + 6 * DAY))
    assert t.get_state("f1").get("disease_severity") > s_before


# ── temporal database (bitemporal) ───────────────────────────────────────────

def test_temporal_as_known_at_hides_late_events():
    store = TemporalStore()
    store.append_event(weather_event("f1", temp_c=30, valid_time=NOW))
    late = soil_sensor_event("f1", soil_moisture_pct=20, valid_time=NOW)
    late.ingest_time = NOW + 2 * DAY
    store.append_event(late)
    early = store.events_as_known_at("f1", valid_to=NOW + DAY, known_at=NOW + 3600)
    later = store.events_as_known_at("f1", valid_to=NOW + DAY, known_at=NOW + 3 * DAY)
    assert len(early) == 1 and len(later) == 2


def test_service_state_as_of_time_travel():
    t = _twin()
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=40, valid_time=NOW))
    t.ingest(disease_event("f1", disease="Blast", severity=0.2, valid_time=NOW + DAY))
    past = t.state_as_of("f1", valid_to=NOW + 3600)   # before disease
    assert past.get("disease_severity") is None
    present = t.get_state("f1")
    assert present.get("disease_severity") is not None


# ── replay + counterfactual ──────────────────────────────────────────────────

def test_replay_reconstructs_live_state():
    t = _twin()
    for i, ev in enumerate([
            weather_event("f1", temp_c=33, humidity_pct=70, rain_prob_pct=10,
                          forecast_rain_mm=0, valid_time=NOW + i * 3600)
            for i in range(3)]):
        t.ingest(ev)
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=42, valid_time=NOW + 4 * 3600))
    live = t.get_state("f1")
    r = t.replay("f1", valid_to=float("inf"))
    assert r["state"]["channels"]["soil_moisture_pct"]["value"] == pytest.approx(
        live.get("soil_moisture_pct"), abs=1e-6)


def test_counterfactual_irrigation_reduces_stress():
    t = _twin()
    t.ingest(weather_event("f1", temp_c=36, humidity_pct=55, rain_prob_pct=5,
                           forecast_rain_mm=0, valid_time=NOW))
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=30, valid_time=NOW + 60))
    inject = [irrigation_event("f1", litres=int(60 * 4046.86 * 2), valid_time=NOW + 120)]
    cf = t.counterfactual("f1", valid_to=NOW + 3600, inject=inject)
    assert cf["divergence"]["soil_moisture_pct"] > 0      # wetter than actual
    assert cf["divergence"]["crop_stress"] < 0           # less stressed than actual


def test_counterfactual_drop_kinds_removes_events():
    t = _twin()
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=30, valid_time=NOW))
    t.ingest(irrigation_event("f1", litres=int(50 * 4046.86 * 2), valid_time=NOW + 60))
    # drop the irrigation → drier, more stressed than actual
    from twin.replay.replay import ScenarioReplay
    r = ScenarioReplay(t.store)
    res = r.counterfactual(t._live["f1"], valid_to=NOW + 3600,
                           transform=lambda e: None if e.kind == SourceKind.IRRIGATION else e)
    assert res.divergence["soil_moisture_pct"] < 0


# ── prediction timeline ──────────────────────────────────────────────────────

def test_timeline_moisture_declines_without_irrigation():
    t = _twin()
    t.ingest(weather_event("f1", temp_c=36, tmax_c=41, tmin_c=28, humidity_pct=50,
                           rain_prob_pct=0, forecast_rain_mm=0, valid_time=NOW))
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=60, valid_time=NOW))
    tl = t.timeline("f1", horizon_days=7)
    assert len(tl) == 7
    assert tl[-1]["soil_moisture_pct"] < tl[0]["soil_moisture_pct"]   # dries out
    assert tl[-1]["sigma"] > tl[0]["sigma"]                           # uncertainty grows
    tl_irr = t.timeline("f1", horizon_days=7, assume_irrigation=True)
    assert tl_irr[-1]["soil_moisture_pct"] > tl[-1]["soil_moisture_pct"]


# ── future simulation ────────────────────────────────────────────────────────

def test_future_simulation_from_live_state():
    t = _twin()
    t.ingest(weather_event("f1", temp_c=35, tmax_c=40, tmin_c=27, humidity_pct=60,
                           rain_prob_pct=10, forecast_rain_mm=2, valid_time=NOW))
    t.ingest(soil_sensor_event("f1", soil_moisture_pct=40, valid_time=NOW))
    futures = t.simulate_future("f1", n_samples=120, seed=7)
    assert len(futures) >= 3
    for f in futures:
        # allow tiny epsilon: percentile rounding on near-constant distributions
        assert f["yield_frac_p10"] <= f["yield_frac_mean"] + 0.02
        assert f["yield_frac_mean"] <= f["yield_frac_p90"] + 0.02
    assert any(f["action"] == "irrigate_today" for f in futures)


# ── streaming bus ────────────────────────────────────────────────────────────

def test_bus_fan_out_and_ingest_publishes():
    bus = InMemoryBus()
    seen = []
    bus.subscribe(lambda e: seen.append(e.kind))
    t = DigitalTwin(bus=bus)
    t.register_farm("f1", crop="Rice", planting_time=NOW - 30 * DAY)
    t.ingest(weather_event("f1", temp_c=30, valid_time=NOW))
    assert seen == [SourceKind.WEATHER]          # downstream consumers notified
    assert len(bus.published) == 1
