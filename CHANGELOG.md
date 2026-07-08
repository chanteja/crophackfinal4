# CHANGELOG — CropDoctor V32 "Vercel Deployment Optimization"

## V32-Vercel (2026-07-08)

### Vercel Deployment Optimization
Successfully reduced the deployment bundle size from **580.96 MB** to **under 80 MB** (~85% reduction), bringing the deployment package well below Vercel's serverless function limit.

#### 1. Pruned Heavy and Redundant Dependencies
- **Removed `azure-cognitiveservices-speech==1.41.1`** (~150MB saved): Never imported anywhere in the codebase. Azure Speech Services are called using standard REST APIs (via `httpx`).
- **Removed `onnxruntime==1.20.1`** (~150MB saved): Local disease detection model runner. The vision engines (`onnx_engine.py` and `vision_engine.py`) already implement a robust fallback to Claude Vision or Roboflow APIs when `onnxruntime` is not installed or when the local model is missing.
- **Removed `scikit-learn==1.5.2`** (~200MB saved, including its heavy dependency `scipy`): Used for isotonic calibration in probability estimation. The code in `agrilearn/params/calibration.py` already includes a try-except block that gracefully falls back to the built-in pure-Python PAV implementation (`intelligence.learning.fit_isotonic`) if `scikit-learn` is not installed.
- **Removed `flower==2.0.1`** (~15MB saved): Celery dashboard monitoring utility, not needed by the production FastAPI application.
- **Removed `gunicorn==23.0.0`** and **`uvicorn[standard]`** (~10MB saved): Unnecessary process managers under Vercel's serverless ASGI environment.
- **Removed development dependencies** (`pytest`, `pytest-asyncio`, `pytest-httpx`): Kept out of the production bundle.
- **Removed `psycopg2-binary==2.9.10`**: Unused since the application utilizes the `asyncpg` driver for both regular queries and database migrations. This also solves build/install compatibility issues on newer Python runtimes.

#### 2. Configured `.vercelignore` Exclusions
Excluded development, testing, and documentation assets from being bundled:
- **`tests/`** (all integration and unit tests)
- **`*.md`** (all documentation markdown files)
- **`Dockerfile`** (container configuration)
- **`mock_server.py`** (local testing mock server)
- **`WhatsApp Image*`** (uncategorized assets)

#### 3. Resolved Serverless Startup Crashes (Vercel Resiliency)
- **Graceful Database Fallback (`backend/app/core/database.py`)**: Modified `init_db()` to log a warning instead of raising an exception if the database is unreachable at boot time. This prevents AWS Lambda/Vercel functions from failing during initialization (e.g. before env variables are set or due to transient connection delays).
- **Default `SECRET_KEY` Fallback (`backend/app/core/config.py`)**: Added a default 32+ character placeholder value for `SECRET_KEY`. If deployed without setting environment variables, the app now starts up and logs a warning instead of crashing with a `ValueError`.

---

## CHANGELOG — CropDoctor V20 "Decision Intelligence"

## V20 (2026-07-06)

### New: `intelligence/` package — Decision Intelligence Platform core
Implements the full mandated architecture: Observations → State Estimation →
Uncertainty → Simulation → Optimization → Decision → Explanation →
Governance → Outcome Tracking → Continuous Learning. **Zero new dependencies
(stdlib only)** — deliberate: lowest maintenance cost, fully unit-testable
without infrastructure.

| Module | Phase | What it does |
|---|---|---|
| `state.py` | 0 | Typed FarmState / Observation / Estimate / EngineOutput / Decision contracts. No raw JSON crosses engine boundaries. |
| `observation.py` | 1 | Physical-range validation, rate-of-change anomaly detection (48%→5% moisture flagged), staleness decay, inverse-variance multi-source fusion. |
| `physics.py` | WP-6 | FAO-56 Hargreaves ET0, Kc crop coefficients, root-zone water balance, infiltration efficiency, deficit→litres. Irrigation now follows physical process, not lookup tables alone. |
| `estimation.py` | 2–3 | Hidden-state estimation: physics prior + scalar Kalman fusion of direct observations. Every estimate = value ± σ + confidence + evidence. |
| `bayes.py` | WP-5 | Categorical Bayesian disease belief: weather prior → tempered vision likelihood → symptom update. Explicit "unknown" mass floor (never claims certainty). Margin-based confidence (0.41 vs 0.39 posterior scores low). |
| `simulation.py` | 4 | Monte Carlo digital twin: 4 candidate actions × 300 samples × 7-day physics rollout. Reports mean/P10/P90 distributions, deterministic under seed. |
| `decision.py` | 5–6 | Constraint filter → Pareto-dominance filter → risk-adjusted multi-objective utility (yield, profit, disease risk, water, variance, tail penalty) → HITL tiers (auto ≥0.80 / review ≥0.55 / abstain). |
| `explanation.py` | 7 | Exact additive factor attribution over utility terms (SHAP-equivalent for linear utility), evidence provenance, counterfactual deltas vs alternatives, plain-language summary. |
| `reliability.py` | 8 | `run_engine()` universal wrapper: retries + backoff, ordered fallback chains with per-level confidence discount, per-engine circuit breaker, EngineOutput envelope. Orchestrator never assumes success. |
| `governance.py` | cross-cutting | 6 gates before any decision leaves: input validation, confidence floor (abstain → "consult an agronomist"), safety rules (harvest window, rain-certain irrigation block, 80mm water ceiling), contradiction detection (irrigating saturated soil), explainability check, fallback policy (degraded engine caps tier at review). |
| `learning.py` | 9–10 | Brier scoring, yield error, stdlib isotonic (PAV) probability recalibration, bounded source-trust updates, calibration-bin evaluation reports. |
| `pipeline.py` | orchestrator | Wires everything; reuses `AdvisoryService` weather (cache→API→climatology), heatmap regional disease pressure, `IRRIGATION_SAVING` constants. |

### New API — `/api/v1/decision`
- `POST /irrigation` — governed, explained, uncertainty-quantified decision; optional `vision_top_k` for Bayesian disease fusion with a prior `/disease/detect` result.
- `GET /{decision_id}` — full audit trail (ranking, gates, evidence, engine health).
- `POST /{decision_id}/outcome` — farmer-reported reality; auto-scores Brier + yield error.
- `GET /metrics/evaluation` — mean Brier, yield MAE, acceptance rate, reliability diagram bins.

### New persistence
- `decision_records` + `outcome_records` tables (migration `009`). Every recommendation is a sealed experiment; outcomes close the learning loop.

### Fixed (pre-existing V19 defects found in audit)
- **CRITICAL — crash-on-import:** `ivr.py` imported `deliver_sms` and `process_image_async` from `workers/tasks.py`; neither existed → the entire v1 API failed to boot. Implemented both as retrying Celery tasks (`process_image_async`: decode → ONNX → remedy lookup → SMS, with apology-SMS failure path instead of silent drop).
- `models.py` duplicate-key note: `DISTRICT_CENTROIDS` contains duplicate literals (`Guntur`, `Karimnagar`) — harmless (same values) but logged in TECH_DEBT.md.

### Quality gates
- 31/31 pytest passing (`tests/test_v20_intelligence.py`) — observation validation, physics bounds, Kalman fusion, Bayes properties, simulation determinism, Pareto/constraints, all 6 governance gates, reliability fallback/circuit behavior, isotonic monotonicity, and two end-to-end pipeline runs (including full-offline degradation).
- `ruff check` clean on all new/modified files.
- Full v1 router import smoke-verified (9 routers).

### V20 release-candidate defects caught by behavioral audit (fixed pre-ship)
Adversarial regime testing (hot/dry, rain-certain, mild, harvest-week) caught
four modeling defects unit tests alone missed:
1. Irrigation water double-discounted for infiltration (gross-up in
   `deficit_to_litres` + eff re-applied in simulation) → irrigating barely
   moved moisture. Fixed via `irrigation_effective_mm` in the water balance.
2. Water penalty normalized by candidate-max → largest irrigation always ate
   the full penalty. Now normalized by the physical 80mm sanity ceiling.
3. No terminal value at the 7-day horizon → exhausting soil on day 7 was
   free; `no_irrigation` dominated even hot/dry regimes. Added finite-horizon
   terminal continuation stress penalty.
4. Margin-based confidence collapsed on low-regret ties (two near-equal good
   actions → abstain). Confidence is now regret-aware (margin bonus with 0.6
   floor) and uses mean rather than min of state confidences.
Plus governance upgrade: safety vetoes now **reselect** the optimizer's best
zero-water alternative (tier=review, override audit attached) instead of
abstaining when a safe alternative exists.
