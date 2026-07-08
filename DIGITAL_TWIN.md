# DIGITAL TWIN — CropDoctor V23 Real-Time Twin

> V20's twin was a **batch** Monte-Carlo run at decision time — a snapshot.
> V23 is a **living** per-farm twin that stays continuously synchronised with
> seven real-world streams, remembers its whole history bitemporally, projects
> the future, and can replay any past — actual or counterfactual.

Fully additive: every V1–V22 API and behaviour is unchanged. The batch
simulator is not deleted — it is now *fed by the live twin* instead of a single
weather pull.

---

## 1. What the twin synchronises with

| Stream | Event kind | Channel(s) updated | Model |
|---|---|---|---|
| Weather | `weather` | temp, tmax/tmin, rain prob, forecast rain, humidity | drives ET₀ / water balance |
| Satellite (NDVI) | `satellite` | `ndvi` | vigor → stress correction (cloud-aware) |
| Soil sensors | `soil_sensor` | `soil_moisture_pct` (fused) | inverse-variance fusion |
| Market prices | `market` | `market_price` | economics for future sim |
| Farmer actions | `farmer_action` | action log (+ irrigation) | provenance |
| Irrigation history | `irrigation` | `soil_moisture_pct`, cumulative L | physics water balance |
| Disease progression | `disease` | `disease_severity`, belief | logistic epidemic model |

Derived channels (`crop_stress`, `expected_yield_frac`, `water_deficit_mm`) are
re-computed from physics after **every** event, so the state is always consistent.

---

## 2. Architecture (event-driven + streaming)

```
 producers ──► twin.events stream ──► consumer ──► DigitalTwin.ingest ──┐
 (weather poll, satellite,            (Redis XREADGROUP / in-mem bus)    │
  sensor gateway, IVR/TG)                                                │
                                                                         ▼
                          ┌───────────────── ingest (single write path) ───────────────┐
                          │  synchronise live state → append to temporal log →          │
                          │  snapshot → publish downstream (dashboard/analytics)         │
                          └──────────────────────────────────────────────────────────────┘
                                     │                 │                │
                             live TwinState     bitemporal store   prediction timeline
                             (value ± σ,        (valid × txn time)  replay / counterfactual
                              provenance,                           future simulation
                              freshness)
```

- **Event-driven updates** — `twin/sync/synchronizer.py`. Each event folds into
  state via a per-source reducer, then dependent channels are re-derived. Late /
  out-of-order events are guarded (`_is_stale`) so a stale packet can't clobber
  newer data.
- **Streaming architecture** — `twin/bus.py`: `InMemoryBus` (tests / single node)
  and `RedisStreamBus` (`XADD`/`XREADGROUP`, consumer groups, acks). A Celery
  task `twin_stream_consumer` drains the stream every minute.
- **State synchronisation** — overlapping sensor sources are *fused*
  (inverse-variance, staleness-decayed) rather than overwritten
  (`twin/sync/reducers.py::_fuse_into`), reconciling disagreeing sensors + the
  physics prior into one coherent estimate.

---

## 3. Temporal database (bitemporal)

`twin/temporal/store.py`. Two independent time axes:

- **valid_time** — when a fact is true in the world.
- **transaction_time** (`ingest_time` / `recorded_at`) — when the twin recorded it.

Signature query: `events_as_known_at(farm_id, valid_to, known_at)` — *"every
event valid up to V, using only what we had ingested by K"* — reconstructs
exactly the state a past decision saw, even after late or corrected data arrived.
`state_as_of` time-travels to any instant. Tables (migration `012`):
`twin_events`, `twin_state_snapshots` (both bitemporal; epoch-double times).

---

## 4. Prediction timeline · replay · future simulation

- **Prediction timeline** — `twin/timeline/prediction.py`. Rolls physics +
  disease forward N days from the live state; each day carries widening
  uncertainty. Refreshes automatically whenever an event moves the present. A
  `assume_irrigation` flag shows the with/without-irrigation fork.
- **Scenario replay** — `twin/replay/replay.py`. `reconstruct` re-folds the event
  log to any past instant. `counterfactual` re-folds a *modified* stream — drop
  events, edit payloads, or inject new ones ("what if it had rained 20 mm on day
  3", "what if the farmer had irrigated") — and reports the **divergence** from
  what actually happened. Same synchroniser as production ⇒ no drift.
- **Future simulation** — `twin/simulation/future.py`. Seeds the rigorous V20
  Monte-Carlo engine from the *live* twin (fused sensors, NDVI-corrected stress,
  live disease severity) → P10/mean/P90 futures anchored to current reality.

---

## 5. APIs (`/api/v1/twin/*`, all additive)

| Method & path | Purpose |
|---|---|
| `POST /{farm_id}/register` | set farm metadata (crop, soil, planting…) |
| `POST /{farm_id}/event` | ingest a TwinEvent (any of the 7 kinds) |
| `GET  /{farm_id}/state` | live synchronised state + freshness |
| `GET  /{farm_id}/state/as-of?valid_to=&known_at=` | bitemporal time-travel |
| `GET  /{farm_id}/timeline?horizon=7&assume_irrigation=` | prediction timeline |
| `GET  /{farm_id}/events?valid_to=&known_at=` | bitemporal event log |
| `POST /{farm_id}/replay` | reconstruct state at a past instant |
| `POST /{farm_id}/counterfactual` | replay a modified history (inject/drop) |
| `POST /{farm_id}/simulate` | Monte-Carlo futures from live state |
| `POST /{farm_id}/decision` | V20 governed decision + learning on the live twin |

Streaming inbound: Celery beat task `twin_stream_consumer` (every minute) drains
`twin.events` into live state.

---

## 6. Folder structure (new package)

```
twin/
├── events.py           TwinEvent (bitemporal) + 7 typed factories
├── state.py            live multi-channel TwinState (value ± σ, provenance)
├── bus.py              InMemoryBus + RedisStreamBus
├── sync/               reducers.py · disease_model.py · synchronizer.py
├── temporal/           store.py (bitemporal) · postgres.py (durability bridge)
├── timeline/           prediction.py
├── replay/             replay.py (historical + counterfactual)
├── simulation/         future.py (seeds intelligence.simulation)
├── service.py          DigitalTwin composition root
└── api/                deps.py (singleton) · routes.py

backend/app/
├── models/models.py                       + TwinEventRow, TwinStateSnapshotRow
├── alembic/versions/012_v23_digital_twin.py
├── api/v1/__init__.py                      twin router registered
└── workers/tasks.py                        + twin_stream_consumer beat task

tests/test_v23_twin.py                       16 tests
```

---

## 7. Guarantees, verified by tests (`test_v23_twin.py`)

- **Event-driven sync** — sensors drive stress/yield/deficit
  (`test_sync_derives_stress_and_yield_from_sensors`).
- **State synchronisation (fusion)** — two soil sensors reconcile between their
  readings (`test_soil_sensor_fusion_reconciles_two_readings`).
- **Out-of-order safety** — a late weather packet can't clobber newer data
  (`test_out_of_order_weather_does_not_clobber_newer`).
- **Disease progression** — severity grows under conducive weather, stalls
  otherwise (`test_disease_progresses_under_conducive_weather`).
- **Bitemporal DB** — late-ingested events hidden "as known at" earlier time
  (`test_temporal_as_known_at_hides_late_events`, `test_service_state_as_of_time_travel`).
- **Replay = live** — reconstruction reproduces live state exactly
  (`test_replay_reconstructs_live_state`).
- **Counterfactual** — injected irrigation reduces stress; dropped irrigation
  increases it (`test_counterfactual_*`).
- **Prediction timeline** — moisture declines without irrigation, uncertainty
  grows, irrigation fork is wetter (`test_timeline_moisture_declines_without_irrigation`).
- **Future simulation** — coherent P10 ≤ mean ≤ P90 from live state.
- **No regression** — V20+V21+V22+V23 = **81/81 passing**.

Run: `pytest tests/test_v23_twin.py -q`
