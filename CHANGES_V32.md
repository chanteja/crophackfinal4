# CHANGES V32 — Mission-Critical Resilience

Wraps every subsystem in fault tolerance and adds a Decision Orchestrator that
ALWAYS returns a usable recommendation — even if every intelligent subsystem is
down. Fully additive; no existing API changed. See `RESILIENCE.md`.

## New package `resilience/`
- **contracts.py** — `EngineEnvelope` exposing HealthStatus, Confidence, Latency,
  Version, FallbackStatus, RecoveryStatus (every engine returns this).
- Primitives: **health.py** (scoring), **circuit_breaker.py**, **retry.py**,
  **timeout.py**, **cache.py** (L1/L2/L3 last-known-good), **fallback.py**,
  **offline.py**.
- **resilient_engine.py** — wraps any subsystem with all primitives; never raises,
  always returns an envelope (primary→fallback→backup→cached→static).
- **failover.py** — replica pool + recovery orchestration.
- **orchestrator.py** — the Decision Orchestrator: composes resilient sources with
  graceful degradation + a guaranteed static agronomic default → always answers.
- **disaster_recovery.py** — snapshot/restore + RPO/RTO.
- **chaos.py** — fault injection (error/timeout/latency/outage) + scenarios +
  survival verification.
- **observability.py / registry.py** — fleet health board + Prometheus + recovery.
- **service.py** — `ResilienceService` composition root (`add_source` plugs real engines).

## APIs (additive) — `/api/v1/resilience`
`recommend` (never fails), `health`, `chaos`, `recovery/run`, `dr/status`,
`dr/snapshot`, `metrics`.

No new DB tables — resilience is stateless control logic.

## Tests
`tests/test_v32_resilience.py` — 19 tests including "survives total intelligence
outage" and "no single source is a SPOF", plus a chaos suite where all scenarios
return a usable recommendation. Full suite: **211/211 passing**.
