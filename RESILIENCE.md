# MISSION-CRITICAL RESILIENCE — CropDoctor V32

> Assume every service can fail at any time. This layer guarantees that **no
> single service failure prevents a farmer from receiving a useful
> recommendation** — and proves it with chaos testing.

Fully additive over V1–V31.

---

## 1. The universal engine contract

Every engine — healthy or degraded — returns the SAME envelope. Callers read the
envelope, never engine internals, so failure is a *predictable state*, not an
exception.

```
EngineEnvelope
├── HealthStatus     healthy | degraded | unhealthy | offline | recovering
├── Confidence       [0,1]  (scaled down when a fallback answered)
├── Latency          ms
├── Version          engine version string
├── FallbackStatus   primary | fallback | backup | cached | static | none
└── RecoveryStatus   stable | recovering | circuit_open | failed
```

---

## 2. Per-subsystem resilience (the ResilientEngine)

Every subsystem is wrapped so a slow / erroring / timed-out / dead dependency
degrades instead of failing. One call, all fifteen protections:

```
                         ┌──────────────── ResilientEngine.call(key, ctx) ─────────────────┐
                         │                                                                 │
  request ──▶ OFFLINE gate ─▶ CIRCUIT BREAKER ─▶ RETRY(+backoff) ─▶ TIMEOUT ─▶ provider    │
                 │ skip net       │ open? skip        │ transient?     │ deadline    │      │
                 ▼                ▼                    ▼                ▼             ▼      │
            (local only)    instant fallback     re-invoke         abandon slow   HEALTH ── record score
                         │                                                         │        │
                         │  provider failed → next in chain:                       │        │
                         │  PRIMARY ─▶ FALLBACK ─▶ BACKUP model ─▶ CACHED (L1/L2/L3│        │
                         │            last-known-good) ─▶ STATIC safe default       │        │
                         └───────────────────────────────────────────────────────────┐     │
                                                                                      ▼     │
                                                        always returns an EngineEnvelope ───┘
```

- **Health monitoring / scoring** — EWMA success × latency → score + status.
- **Circuit breaker** — closed → open (after N fails) → half-open probe → closed.
- **Retries** — exponential backoff + jitter for transient blips.
- **Timeout handling** — worker-thread deadline; a slow call *is* a failure.
- **Fallback routing** — primary → fallback → backup → cached → static chain.
- **Graceful degradation** — confidence honestly scaled per fallback level.
- **Backup models** — declared as `backup` providers (network-free).
- **Offline mode** — network providers skipped instantly; local/static serve.
- **Cache hierarchy** — L1 (s) → L2 (min) → L3 last-known-good (∞), stale-OK.
- **Automatic failover** — `ReplicaPool` routes to the healthiest replica.
- **Recovery orchestration** — `RecoveryOrchestrator` drives half-open probes.
- **Observability** — per-engine metrics + Prometheus export.

---

## 3. The Decision Orchestrator — always answers

Multiple internally-fault-tolerant sources in priority order, terminated by a
STATIC agronomic default that CANNOT fail. Even total intelligence outage yields
a safe, useful recommendation.

```
  farmer request
       │
       ▼
  ┌──────────────────────── DecisionOrchestrator.decide(ctx) ─────────────────────────┐
  │  try in priority order, take the first fresh+confident answer, else best usable:    │
  │                                                                                     │
  │   1. Multi-Agent  ─(down?)─▶ 2. Causal ─(down?)─▶ 3. V20 Optimiser ─(down?)─▶        │
  │        │ full           │ full            │ full                                     │
  │        ▼                ▼                 ▼                                          │
  │   ┌──────────────────────────────────────────────────────────────────────────┐     │
  │   │ 4. STATIC agronomic default  (rule-based, offline, cannot fail) ◀── minimal │     │
  │   └──────────────────────────────────────────────────────────────────────────┘     │
  └──────────────────────────────────────────────────────────────────────────────────┘
       │
       ▼
  OrchestratedDecision{ recommendation, source, confidence,
                        resilience_level: full|degraded|minimal|offline,
                        degraded, usable=TRUE (always), sources_report, explanation }
```

Chaos-verified degradation path (all five scenarios return a usable answer):

| Scenario | Served by | Level |
|---|---|---|
| top source errors | causal | full |
| top source times out | causal | full |
| two sources out | optimiser | full |
| **all intelligence out** | **static default** | **minimal** |
| everything flaky (50%) | best survivor / static | full→minimal |

---

## 4. Chaos, DR, observability

- **Chaos testing** — `ChaosMonkey` injects errors/timeouts/latency/outages into
  named scenarios and asserts the orchestrator still returns a usable
  recommendation; providers are restored afterwards.
- **Disaster recovery** — `DisasterRecovery` snapshots/restores state and tracks
  **RPO** (data-loss window) and **RTO** (restore time), with backup rotation.
- **Observability** — `ResilienceObservability` aggregates a fleet health board
  (platform health score, degraded engines, circuit states) + Prometheus metrics.

---

## 5. APIs (`/api/v1/resilience/*`, additive)

| Method & path | Purpose |
|---|---|
| `POST /recommend` | the always-answering recommendation (never fails) |
| `GET  /health` | fleet health board (platform score, degraded engines) |
| `POST /chaos` | run the chaos suite, report survival |
| `POST /recovery/run` | drive recovery of open circuits |
| `GET  /dr/status` · `POST /dr/snapshot` | disaster-recovery status / backup |
| `GET  /metrics` | Prometheus metrics |

No new DB tables — resilience is stateless control logic over the live engines.

---

## 6. Folder structure (new package)

```
resilience/
├── contracts.py          EngineEnvelope + HealthStatus/FallbackStatus/RecoveryStatus
├── health.py             health scoring
├── circuit_breaker.py    closed/open/half-open
├── retry.py · timeout.py retries, backoff, deadlines
├── cache.py              L1/L2/L3 last-known-good
├── fallback.py           primary→fallback→backup→static routing
├── offline.py            offline mode
├── resilient_engine.py   wrap any subsystem → always returns an envelope
├── failover.py           replica pool + recovery orchestration
├── orchestrator.py       Decision Orchestrator (always answers) + static default
├── disaster_recovery.py  snapshot/restore, RPO/RTO
├── chaos.py              fault injection + scenarios
├── observability.py      fleet health + Prometheus
├── registry.py           engine registry + fleet health + recovery
├── service.py            ResilienceService composition root
└── api/                  routes.py

backend/app/api/v1/__init__.py   resilience router registered
tests/test_v32_resilience.py     19 tests
```

---

## 7. Guarantees, verified by tests (`test_v32_resilience.py`)

- **Universal contract** — envelope exposes all six fields (`test_envelope_exposes_all_six_fields`).
- **Every primitive** — health, circuit breaker, retry, timeout, cache stale,
  offline (`test_health_*`, `test_circuit_*`, `test_retry_*`, `test_timeout_*`,
  `test_cache_*`, `test_offline_*`).
- **ResilientEngine never raises** — always returns an envelope; falls back;
  opens circuit; serves offline (`test_resilient_engine_*`).
- **Orchestrator always answers** — uses best source; degrades on failure; and
  **survives total intelligence outage** via the static net
  (`test_orchestrator_survives_total_intelligence_outage`).
- **No single point of failure** — killing each source in turn still returns a
  recommendation (`test_no_single_source_is_a_spof`).
- **Chaos** — all default scenarios survive; providers restored
  (`test_chaos_suite_all_scenarios_survive`).
- **DR** — snapshot/restore with RPO/RTO (`test_disaster_recovery_snapshot_restore_rpo`).
- **No regression** — V20–V32 = **211/211 passing**.

Run: `pytest tests/test_v32_resilience.py -q`
