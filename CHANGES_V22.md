# CHANGES V22 — Continuous Self-Improvement

V22 closes the learning loop from V21's data flywheel into a **self-improving
control system**. Fully additive; no existing API changed in shape. See
`CONTINUAL_LEARNING.md` for the full design.

## New modules (`agrilearn/`)
- **registry/** — model registry: full learner-state checkpoints, promote,
  **rollback**, lineage/versioning.
- **drift/** — `feature_drift.py` (PSI covariate drift vs frozen reference),
  `model_drift.py` (Page-Hinkley concept drift on the error stream).
- **continual/** — `online_calibration.py` (per-outcome Platt scaling),
  `evaluator.py` (windowed Brier/ECE/mean-reward), `loop.py` (`ContinualLearner`
  online leg), `scheduler.py` (`RetrainingScheduler` guarded control cycle).
- **service.py** — `LearningPlatform` gains `ingest_feedback`, `evaluate`,
  `check_feature_drift`, `refresh_drift_reference`, `self_improve_step`,
  `calibrate_online`, plus a registry/evaluator/drift/continual/scheduler.

## Database (`alembic upgrade head` → migration 011)
New tables: `model_versions`, `continual_state`, `evaluation_records`,
`drift_reports`. ORM models added to `backend/app/models/models.py`.

## APIs (additive)
New `/api/v1/platform`: `feedback/{id}`, `self-improve`, `evaluate`,
`drift/feature`, `drift/reports`, `model/versions`, `model/rollback`,
`model/promote/{version}`. Existing `/decision/{id}/outcome` now runs the full
online loop; `/decision/irrigation` applies online calibration in serving.

## Scheduler
Celery beat task `continual_self_improve` runs the guarded control cycle every
6 hours (feature-drift check → guard/rollback → triggered retrain + version).

## Pipeline
`intelligence/pipeline.py` applies online calibration on top of the batch
isotonic map when a platform with a warmed calibrator is attached.

## Tests
`tests/test_v22_continual.py` — 13 tests including online-calibration ECE
reduction, feature/model drift detection, exact rollback restore, and an
end-to-end guarded self-improvement cycle. Full suite: **65/65 passing**.
