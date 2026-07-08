# CONTINUAL LEARNING — CropDoctor V22 Self-Improving AI

> V21 made the system *learn* from outcomes (a data flywheel).
> V22 closes the loop into a **self-improving control system**: it evaluates
> itself, updates online, retrains automatically, detects drift, and **rolls
> back any change that makes it worse** — versioned and auditable throughout.

All V22 code is **additive**. Existing V1–V21 APIs are unchanged; the outcome
endpoint simply does *more* now (full online loop instead of a single fan-out).

---

## 1. The loop

```
        Observation ─► Decision ─► Farmer Action ─► Ground Truth
            ▲                                            │
            │                                            ▼
      Better Decision                              Evaluation
            ▲                                            │
            │                                            ▼
      Model Update ◄─ (guard: promote or ROLLBACK) ◄─ Online Learning
        (versioned)                                  (reward, calibration,
                                                      bandit, KG, drift)
```

Two cadences run this loop:

| Cadence | Trigger | What runs | Code |
|---|---|---|---|
| **Online** (ms, every report) | a farmer reports ground truth | reward + fan-out, **online calibration**, model-drift update | `continual/loop.py::ContinualLearner.ingest_feedback` |
| **Control** (periodic / Celery) | volume · time · drift | feature-drift check → **guard/rollback** → **retrain + version** | `continual/scheduler.py::RetrainingScheduler.step` |

---

## 2. Components (all in `agrilearn/`)

### Continual loop — `continual/loop.py`
`ContinualLearner.ingest_feedback(decision_id, ground_truth)` is the online leg:
computes reward and fans it to memory/bandit/KG (V21 outcome intelligence),
updates the **online calibrator** from the disease label, and feeds the error
signal to the **model-drift** detector. Holds and persists both online states.

### Online calibration — `continual/online_calibration.py`
Platt scaling `sigmoid(a·logit(p)+b)` updated by one SGD step per label.
Starts at identity (harmless when cold), adapts continuously between the V21
nightly isotonic refits. Applied in serving on top of the batch calibration
(`intelligence/pipeline.py`). Reports incremental ECE.

### Outcome evaluator — `continual/evaluator.py`
Turns a window of resolved decisions into a scalar-comparable report
(mean reward, disease Brier, ECE, acceptance rate, reliability diagram). Its
`score` is what the scheduler uses to decide **promote vs rollback**.

### Feature drift — `drift/feature_drift.py`
Population Stability Index per feature vs a reference distribution frozen at the
last promotion. PSI <0.1 stable, 0.1–0.25 moderate, >0.25 significant → a
retraining *trigger*, not an automatic model change.

### Model drift — `drift/model_drift.py`
Page-Hinkley online change detector on the error stream (1 − reward). Flags a
sustained rise in error without storing history; resets after each promotion so
detection restarts from the new baseline. Rolling window for human-readable
"recent vs baseline".

### Model registry — `registry/model_registry.py`
A **ModelVersion** is a full, restorable checkpoint of *all* learner state
(every learned parameter, the bandit statistics, online-calibration state, drift
reference, KG edges). `snapshot` freezes it, `promote` activates it (canary),
`rollback` restores a previous version atomically. Versions form a lineage with
the metrics they were promoted on — the whole improvement history is auditable.

### Retraining scheduler — `continual/scheduler.py`
`step()` runs one control cycle:
1. **Guard** — compare the active model's *live* score to the score it was
   promoted on; if it regressed beyond tolerance → **rollback** + reset drift.
2. **Train** — if a trigger fired → batch refit (V21 `TrainingPipeline`),
   snapshot + promote a new version, rebuild the drift reference, reset detectors.

This is the guarantee that the system **self-improves rather than merely
self-changes**: every change is measured against its predecessor and reversible.

---

## 3. Database changes (migration `011_v22_continual_learning`)

| Table | Purpose |
|---|---|
| `model_versions` | immutable learner-state checkpoints + promotion metrics (rollback/audit) |
| `continual_state` | JSON blobs for online state (calibration, model-drift, drift reference, scheduler) |
| `evaluation_records` | windowed evaluation metrics per model version |
| `drift_reports` | feature/model drift checks |

Apply: `alembic upgrade head`. ORM models in `backend/app/models/models.py`
(V22 section). Warm-repo + `hydrate()/flush()` durability strategy is unchanged
from V21; the Postgres bridge now also round-trips versions, blobs, evals, drift.

---

## 4. APIs (additive — nothing removed or changed in shape)

New under `/api/v1/platform`:

| Method & path | Purpose |
|---|---|
| `POST /feedback/{decision_id}` | ground truth → online learning (reward, calibration, drift) |
| `POST /self-improve` | run one control cycle (drift check → guard/rollback → retrain) |
| `GET  /evaluate?window=200` | evaluate recent decisions (Brier, ECE, mean reward) |
| `GET  /drift/feature?window=200` | PSI feature-drift report vs reference |
| `GET  /drift/reports?kind=model` | recent drift checks |
| `GET  /model/versions` | registry lineage + active version |
| `POST /model/rollback?to_version=` | roll back (defaults to parent) |
| `POST /model/promote/{version}` | promote a version |

Upgraded (backward-compatible): `POST /api/v1/decision/{id}/outcome` now routes
through the full online loop (`ingest_feedback`) and returns an extra `flywheel`
field. `POST /api/v1/decision/irrigation` applies online calibration in serving.

Automatic scheduler: Celery beat task
`backend.app.workers.tasks.continual_self_improve` runs the control cycle every
6 hours (guarded + versioned; a cheap no-op when no trigger fires).

---

## 5. Folder structure (additions)

```
agrilearn/
├── registry/            model_registry.py        # versioning + rollback
├── drift/               feature_drift.py          # PSI covariate drift
│                        model_drift.py            # Page-Hinkley concept drift
├── continual/           online_calibration.py     # per-outcome Platt scaling
│                        evaluator.py              # windowed quality metrics
│                        loop.py                   # ContinualLearner (online leg)
│                        scheduler.py              # RetrainingScheduler (control cycle)
└── service.py           # LearningPlatform gains registry/continual/scheduler + methods

backend/app/
├── models/models.py                              # + 4 V22 ORM models
├── alembic/versions/011_v22_continual_learning.py
├── api/v1/endpoints/decision.py                  # outcome → full online loop
└── workers/tasks.py                              # + continual_self_improve beat task

tests/test_v22_continual.py                        # 13 tests incl. guarded rollback
```

---

## 6. Guarantees, verified by tests (`test_v22_continual.py`)

- **Online calibration reduces miscalibration** — held-out calibrated ECE <
  raw ECE (`test_online_calibrator_corrects_overconfidence_and_lowers_ece`).
- **Feature drift detected** — PSI flags a covariate shift
  (`test_feature_drift_detector_flags_shift`).
- **Model drift detected** — Page-Hinkley flags degradation within ~10 steps
  (`test_model_drift_page_hinkley_detects_degradation`).
- **Rollback restores state exactly** —
  (`test_registry_snapshot_promote_rollback_restores_state`).
- **Self-improving, not self-degrading** — the control cycle promotes on a good
  score, then **automatically rolls back** when live performance regresses
  (`test_self_improve_cycle_versions_and_guards`).
- **No regression** — V20 (32) + V21 (20) + V22 (13) = **65/65 passing**.

Run: `pytest tests/test_v22_continual.py tests/test_v21_platform.py tests/test_v20_intelligence.py -q`
