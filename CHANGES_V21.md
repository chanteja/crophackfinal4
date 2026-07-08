# CHANGES V21 — From AI Application to AI Platform

V21 turns CropDoctor from a **static** decision system into a **learning
platform** whose intelligence compounds with usage. See `PLATFORM_ARCHITECTURE.md`
for the full design. Nothing in V1–V20 is rewritten; the flywheel is additive
and backward-compatible.

## New package: `agrilearn/`
The learning platform, built as pure logic over an injected repository
(`PlatformRepo`) so the entire flywheel is unit-testable without a database.

- **feature_store/** — versioned, point-in-time feature vectors (47-d).
- **memory/** — proprietary decision memory; k-NN retrieval → outcome-weighted
  action priors.
- **params/** — scoped, versioned learned parameters that REPLACE the V20 static
  constants, with graceful cold-start fallback + isotonic calibration.
- **policy/** — LinUCB contextual bandit + policy engine (model ⊕ bandit ⊕ memory).
- **knowledge_graph/** — agronomic graph with edge weights learned from outcomes.
- **outcome/** — credit assignment (one outcome → many updates) + batch trainer.
- **recommender/** — evolving recommender; two-phase suggest/commit so governance
  keeps veto power. `commit()` = "every recommendation becomes training data".
- **service.py** — `LearningPlatform` composition root.
- **repositories/** — `InMemoryRepo` (tests + single node) + Postgres bridge.

## Database (`alembic upgrade head` → migration 010)
New tables: `feature_snapshots`, `decision_memory`, `learned_parameters`,
`policy_state`, `kg_edges`, `learning_events`. ORM models added to
`backend/app/models/models.py`.

## APIs
New `/api/v1/platform/*`: `flywheel`, `train`, `kg/susceptible`, `kg/stats`,
`memory/similar/{id}`, `params`, `decision/{id}/outcome`. Existing
`/decision/irrigation` and `/decision/{id}/outcome` upgraded to use and feed the
flywheel (fully backward-compatible).

## Pipeline
`intelligence/pipeline.py::decide_irrigation(..., platform=…)` now:
1. resolves scoped learned params (stress thresholds, Ky, disease prior, utility
   weights, isotonic calibration) — falling back to V20 constants when cold;
2. after governance, runs suggest → safe-adopt (re-validated) → commit.
`intelligence/estimation.py` gained optional learned-override arguments (the
`intelligence/` layer stays dependency-free; the pipeline is the seam).

## Dependencies
`scikit-learn==1.5.2` (isotonic calibration / online learners). `river`
optional; all ML deps degrade gracefully to stdlib if absent.

## Tests
`tests/test_v21_platform.py` — 20 pure-logic tests, including
`test_flywheel_improves_recommendation_quality` which proves recommendation
accuracy rises from ~random to >0.8 purely from accumulated outcomes.
V20 suite: 32/32 still passing.
