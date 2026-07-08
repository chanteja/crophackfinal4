# CHANGES V23 — Real-Time Digital Twin

Replaces the batch Monte-Carlo twin with a **living**, continuously-synchronised
per-farm twin. Fully additive; no existing API changed. See `DIGITAL_TWIN.md`.

## New package `twin/`
- **events.py** — bitemporal `TwinEvent` + 7 source factories (weather,
  satellite/NDVI, soil sensor, market, farmer action, irrigation, disease).
- **state.py** — live multi-channel `TwinState` (value ± σ, provenance,
  freshness); bridges to the V20 `FarmState`.
- **bus.py** — streaming event bus: `InMemoryBus` + `RedisStreamBus` (Streams,
  consumer groups, acks).
- **sync/** — per-source reducers (with inverse-variance sensor fusion),
  logistic disease-progression model, and the event-driven `StateSynchronizer`
  (physics re-derivation + out-of-order guard).
- **temporal/** — bitemporal store (valid × transaction time) with
  `events_as_known_at` / `state_as_of`; Postgres durability bridge.
- **timeline/** — forward `PredictionTimeline` with growing uncertainty.
- **replay/** — historical reconstruction + counterfactual replay (inject/drop).
- **simulation/** — `FutureSimulator` seeding the V20 MC engine from live state.
- **service.py** — `DigitalTwin` composition root; **api/** singleton + routes.

## Database (`alembic upgrade head` → migration 012)
New tables: `twin_events`, `twin_state_snapshots` (bitemporal). ORM models added
to `backend/app/models/models.py`.

## APIs (additive) — `/api/v1/twin`
`register`, `event`, `state`, `state/as-of`, `timeline`, `events`, `replay`,
`counterfactual`, `simulate`, `decision`.

## Streaming
Celery beat task `twin_stream_consumer` drains the `twin.events` Redis stream
into live state every minute.

## Tests
`tests/test_v23_twin.py` — 16 tests (sync, fusion, out-of-order, disease
progression, bitemporal time-travel, replay, counterfactual, timeline, future
sim, bus). Full suite: **81/81 passing**.
