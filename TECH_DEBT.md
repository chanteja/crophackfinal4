# TECH_DEBT — CropDoctor V20

Honest register. Every item states impact and the cheapest correct fix.

## High priority
1. **Rain volume heuristic** (`pipeline.py`): OWM 2.5 free tier gives rain
   *probability*, not mm. Current mapping `mm ≈ prob × 12` is a placeholder
   with unquantified error. Fix: NASA POWER daily precipitation (free, keyless)
   as a second fused observation. ~1 day.
2. **Soil-moisture prior anchor** (`estimation.py`): the 7-day water-balance
   simulation starts from an assumed 65%. σ=12 is honest about this, but the
   prior is biased for farms irrigated recently. Fix: persist last decision's
   post-action moisture per farm_id and roll it forward. ~1 day.
3. **Humidity default** (`pipeline.py`): OWM daily normalization
   (`_normalise_owm_25`) does not surface humidity, so the disease prior uses
   a 65% default. Fix: add humidity to the existing normalizer (one field). ~1 h.
4. **No auth on `/decision`**: consistent with the rest of the public API
   (only B2B has API keys), but decisions write to the DB. Fix: reuse the B2B
   `X-API-Key` dependency for POST endpoints before external exposure.

## Medium priority
5. **Circuit breaker is per-process** (`reliability.py`): with multiple
   uvicorn workers each holds its own failure count. Correct behavior,
   slower opening. Fix: Redis-backed breaker (get_redis already exists). ~0.5 day.
6. **Yield/economics constants uncalibrated** (`simulation.py`):
   `YIELD_VALUE_INDEX`, water cost, disease loss factors are literature-shaped
   but not fitted to Indian district data. The relative ranking of actions is
   robust to these; absolute profit numbers are not — which is why the API
   labels it `profit_index`, not ₹. Fix path: fit from `outcome_records` +
   `market_prices` (table already exists).
7. **Isotonic calibration not yet in the live path**: implemented and tested,
   gated on ≥30 outcomes; wiring into `bayes.update_with_vision` output is a
   3-line change once data exists (deliberate — calibrating on nothing is
   worse than identity).
8. **`state_snapshot` JSON duplication**: estimates serialized into
   `decision_records` denormalize evidence strings. Acceptable at current
   scale; consider a compact schema past ~1M rows.

## Pre-existing (inherited, documented not fixed)
9. `DISTRICT_CENTROIDS` in `advisory_service.py` has duplicate dict literals
   (`Guntur`, `Karimnagar`) — identical values, zero behavior impact, but a
   linter trap. Left untouched to avoid churn in a heavily-annotated file.
10. `tests/test_v15_stt.py` requires live STT credentials — not runnable in CI.
11. `callbot_engine.py` (1,245 lines) mixes state machine + NLU + rendering;
    candidate for the same engine-decomposition treatment as V20's pipeline.

## Deliberate simplifications (not debt)
- Scalar Kalman instead of full EnKF: correct for one fused scalar per
  variable; upgrade path documented in ROADMAP.
- stdlib `random` Monte Carlo instead of numpy: 8,400 steps ≈ <30 ms; numpy
  would add a hard dependency to the intelligence package for ~10 ms.
- Linear utility: makes factor attribution *exact* (zero-error explanations),
  which is worth more to trust than a nonlinear utility is to accuracy today.
