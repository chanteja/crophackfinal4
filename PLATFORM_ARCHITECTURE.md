# PLATFORM ARCHITECTURE — CropDoctor V21 Learning Platform

> V20 made every recommendation a *mathematically justified decision*.
> V21 makes every recommendation a *learning event*: the system's intelligence
> now compounds with every farmer, every decision, and every outcome.

---

## 1. The thesis: a moat made of outcomes, not algorithms

The V20 system is excellent but **static**. Its priors are hard-coded constants
(`SOURCE_TRUST`, `STRESS_THRESHOLD_PCT`, `HIGH_HUMIDITY_DISEASES`,
`UtilityWeights`, the Ky yield factor). A competitor who reads the code can copy
it in a weekend, because the intelligence *is* the code.

V21 relocates the intelligence into an asset a competitor **cannot** copy: the
accumulated, attributed outcome history of real farms, distilled into learned
parameters, a contextual policy, a decision memory, and a knowledge graph. The
defensibility is a **data flywheel with compounding local and global network
effects**:

```
                 more farmers use CropDoctor
                          │
                          ▼
        more decisions ─► more feature snapshots
                          │
                          ▼
        more outcomes reported (yield, disease, rain)
                          │
             ┌────────────┴─────────────┐
             ▼                          ▼
   outcome intelligence         decision memory grows
   updates params, KG,          (denser retrieval,
   bandit, calibration          sharper neighbour priors)
             │                          │
             └────────────┬─────────────┘
                          ▼
        recommendations get better — especially in the
        regions/crops with the most local data
                          │
                          ▼
        better outcomes → more trust → more farmers  ⟲
```

Two things make this hard to replicate:

1. **Scoped learning (local network effect).** Parameters are learned per
   `district:` and `crop:` scope, so the system gets sharper for a farmer *as
   more farmers near them, growing what they grow, use it*. A new entrant is not
   one model behind — they are behind *in every district and every crop
   simultaneously*.
2. **Attribution honesty (quality moat).** Outcomes only credit an action when
   the farmer actually followed the advice. Copying our *outputs* doesn't
   reproduce the *attributed causal signal* that trained them.

---

## 2. What changed vs V20

| Concern | V20 (Decision Intelligence) | V21 (Learning Platform) |
|---|---|---|
| Priors | Static constants in code | **Learned, scoped, versioned** parameters (`agrilearn/params`) |
| Disease probability | Raw posterior | **Isotonically calibrated** from real incidence |
| Action selection | Utility optimiser only | Optimiser **+ contextual bandit + memory prior** (`agrilearn/policy`, `agrilearn/recommender`) |
| Similar past cases | — | **Decision memory** with k-NN retrieval (`agrilearn/memory`) |
| Agronomic relations | Implicit in code | **Knowledge graph** with learned edge weights (`agrilearn/knowledge_graph`) |
| Outcome data | Stored, scored, unused | **Outcome intelligence**: one outcome → many model updates (`agrilearn/outcome`) |
| Every recommendation | Persisted for audit | **Persisted as training data** (`learning_events`) |
| Feature provenance | Ad-hoc | **Point-in-time feature store** (`agrilearn/feature_store`) |

**Backward compatibility is total.** With no platform attached (or a cold one),
`decide_irrigation` behaves *exactly* like V20 — the learned overrides fall back
to the V20 constants, and the recommender's learn-weight is ~0. The system only
diverges from V20 once it has earned statistical trust from outcomes.

---

## 3. Subsystems

All subsystems are **pure logic over an injected repository** (the V20
discipline), so the whole flywheel is unit-testable with zero infrastructure.
The composition root is `agrilearn/service.py::LearningPlatform`.

### 3.1 Feature store — `agrilearn/feature_store/`
A single, **versioned** definition of every signal a learner may use
(`FEATURE_SET_V1`), plus *point-in-time-correct* assembly: every snapshot is
built from the `FarmState` **as it was scored** and stamped with the decision
id — so training never leaks future information. `assemble()` yields a
human-readable dict; `vectorize()` yields the fixed-order 47-d normalised vector
shared by the embedder, bandit, and calibrators.

### 3.2 Decision memory — `agrilearn/memory/`
The proprietary retrieval layer. Every decision is remembered as
`(embedding, context, action)`; when the outcome arrives it is written back as a
reward. At serve time the recommender asks *"what happened last time we faced a
situation like this?"* and gets a **similarity-weighted reward per action**
drawn only from our own farmers' realities. Cosine k-NN today; identical
interface over pgvector/FAISS at scale.

### 3.3 Learned parameters — `agrilearn/params/`
A versioned, **scoped** key–value store that replaces the V20 constants. Scope
resolution is most-specific-first: `district:Warangal ► crop:Rice ► global ►
hard-coded default`. `LearnedConstants` is the façade the pipeline calls; every
getter degrades gracefully to the V20 default. `IsotonicCalibrator` wraps the
V20 PAV recalibrator (or scikit-learn's `IsotonicRegression` when available).

### 3.4 Policy engine — `agrilearn/policy/`
A **LinUCB contextual bandit** learns the *residual* between what the physics
model believes and what actually happens, per context. `PolicyEngine` fuses
model utility + bandit UCB + memory reward into one ranking, with an
**evidence-scaled trust** so a cold system defers entirely to physics and only
lets learning steer once arms have been pulled enough. Exploratory picks are
flagged (`mode="explore"`) and surfaced for human review.

### 3.5 Knowledge graph — `agrilearn/knowledge_graph/`
A typed agronomic graph (`crop → disease`, `disease → weather_regime`,
`action → context`, `disease → region`, `disease ↔ disease`). Seeded with
textbook agronomy at low confidence; edge weights move toward the empirical
success rate as observations accumulate (Beta-mean blend), and PMI discovers
co-occurrences no one seeded. It is a **queryable, attributable compression of
every outcome the platform has ever seen**.

### 3.6 Outcome intelligence — `agrilearn/outcome/`
**Credit assignment: one outcome → many updates.** `compute_reward` maps a
partial, heterogeneous outcome onto a scalar reward plus an `attributable`
flag (a good yield after ignored advice must not credit our action).
`OutcomeIntelligence.ingest` fans the reward out *online* to memory, bandit, and
KG. `TrainingPipeline.run` is the *batch* refit: scoped calibration, empirical
disease priors, stress thresholds, Ky bias-correction, and weather-source trust
— each guarded by a minimum-sample count so learning is monotone-in-evidence.

### 3.7 Evolving recommender — `agrilearn/recommender/`
Two-phase so safety is never bypassed. `suggest()` is pure (fuse + provenance,
no writes); the pipeline re-validates any override through **governance** before
adopting it. `commit()` performs the two flywheel writes for the *final* action
(feature snapshot + memory record + append-only learning event) — the concrete
*"every recommendation becomes training data"* guarantee.

---

## 4. Updated decision pipeline

```
 Observation → Estimation → Bayes → Simulation → Optimise → Explain → Govern
      │            ▲  ▲                              ▲                    │
      │            │  │ learned stress thresholds,   │ learned utility    │
      │            │  │ Ky, disease prior            │ weights            │
      │            │  └──────────── agrilearn/params ─┘                    │
      │            └── learned isotonic calibration on disease posterior  │
      ▼                                                                    ▼
  feature snapshot                                          suggest → safe-adopt
  (agrilearn/feature_store)                                 → commit (training data)
                                                            (agrilearn/recommender)
                                                                          │
                              outcome reported ─────────────────────────► │
                                                                          ▼
                              outcome intelligence: memory + bandit + KG (online)
                              training pipeline: scoped params (batch)
```

Integration seam: `intelligence/pipeline.py::decide_irrigation(..., platform=…)`.
The `intelligence/` layer stays dependency-free — it accepts learned values as
plain optional arguments; only the pipeline imports `agrilearn`.

---

## 5. Database changes (migration `010_v21_learning_platform`)

Six JSON-backed tables (the durable backing for the warm in-memory repo):

| Table | Purpose | Key columns |
|---|---|---|
| `feature_snapshots` | point-in-time feature vectors | `entity_id`, `decision_id`, `features`, `ts` |
| `decision_memory` | context embedding + outcome (k-NN) | `decision_id` (uniq), `embedding`, `context`, `reward` |
| `learned_parameters` | scoped, versioned learned values | uniq(`name`,`scope`), `value`, `n_observations`, `version` |
| `policy_state` | serialised bandit sufficient stats | `key` (uniq), `payload`, `n_updates` |
| `kg_edges` | learned agronomic graph edges | uniq(`source`,`relation`,`target`), `weight`, `n_observations` |
| `learning_events` | append-only training records | `decision_id` (uniq), `predicted`, `reward`, `outcome`, `consumed_by_training` |

Apply: `alembic upgrade head`. ORM models live in `backend/app/models/models.py`
(V21 section). Production notes: prefer `JSONB`; use `pgvector` on
`decision_memory.embedding` for large-scale k-NN.

**Persistence strategy.** Learners are synchronous and serve-time hot; the app
is async. We run a **warm `InMemoryRepo` per worker** as the online store and
use `agrilearn/repositories/postgres.py` to `hydrate()` it on startup and
`flush()` mutated state back — all best-effort, never raising into a request.
For a single rural node the in-memory repo *is* the store; for multi-node, the
batch trainer reads events from Postgres.

---

## 6. APIs

New router `/api/v1/platform/*` (`agrilearn/api/routes.py`):

| Method & path | Purpose |
|---|---|
| `POST /api/v1/platform/decision/{id}/outcome` | Fan one outcome out to every learner (online) |
| `POST /api/v1/platform/train` | Run the batch parameter refit; returns an audit report |
| `GET  /api/v1/platform/flywheel` | Flywheel health (data volume, learned params, KG size, bandit updates) |
| `GET  /api/v1/platform/kg/susceptible?crop=Rice` | Diseases for a crop, ranked by learned edge weight |
| `GET  /api/v1/platform/kg/stats` | Knowledge-graph size + learned-edge count |
| `GET  /api/v1/platform/memory/similar/{id}?k=8` | Nearest past decisions + their outcomes |
| `GET  /api/v1/platform/params?scope=crop:Rice` | Inspect learned parameters |

Existing endpoints upgraded (backward-compatible):
- `POST /api/v1/decision/irrigation` now attaches the platform → uses learned
  params **and** records the decision as training data.
- `POST /api/v1/decision/{id}/outcome` now also fans the outcome into the
  flywheel (returns an extra `flywheel` field).

---

## 7. Folder structure

```
agrilearn/                         # the learning platform (NEW)
├── service.py                     # LearningPlatform — composition root
├── feature_store/                 # point-in-time features (registry, store)
├── memory/                        # decision memory + deterministic embeddings
├── params/                        # scoped learned params, defaults, calibration
├── policy/                        # LinUCB bandit + policy engine
├── knowledge_graph/               # schema/seed + learnable graph
├── outcome/                       # reward, online intelligence, batch training
├── recommender/                   # evolving recommender (suggest/commit)
├── repositories/                  # PlatformRepo protocol, InMemory, Postgres bridge
└── api/                           # deps (singleton) + /platform routes

intelligence/                      # V20 engines — UNCHANGED except estimation.py
└── pipeline.py, estimation.py     #   (optional learned-override args; seam to agrilearn)

backend/app/
├── models/models.py               # + 6 V21 ORM models
├── alembic/versions/010_*.py      # + migration
└── api/v1/endpoints/decision.py   # wired to the platform

tests/test_v21_platform.py         # 20 pure-logic tests incl. flywheel-improvement proof
```

---

## 8. Guarantees, verified by tests

- **Every recommendation becomes training data** — `commit()` writes a
  `LearningEvent`; `test_platform_flywheel_stats_reflect_activity`.
- **Every decision improves future decisions** — online fan-out + batch refit;
  `test_flywheel_improves_recommendation_quality` shows measured accuracy rising
  from a near-random baseline to >0.8 purely from outcomes.
- **Learning is safe** — overrides re-validated through governance; the policy
  defers to the model when cold (`test_policy_defers_to_model_when_cold`).
- **Learning is local** — scoped params sharpen one crop/district without
  disturbing others (`test_param_scope_resolution_and_fallback`).
- **Learning is monotone-in-evidence** — every learner is min-sample-guarded;
  training is idempotent (`test_training_learns_scoped_params_and_is_idempotent`).
- **No V20 regression** — 32/32 V20 tests still pass.

Run: `pytest tests/test_v21_platform.py tests/test_v20_intelligence.py -q`
