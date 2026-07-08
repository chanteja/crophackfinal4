# ARCHITECTURE — CropDoctor V20 Decision Intelligence Platform

## Core principle

CropDoctor is a **Decision Optimization System**, not a chatbot:

    Decision = argmax_{a ∈ A} U(a | S)    subject to constraints

where S is the estimated (hidden) farm state, A the candidate action set, and
U a risk-adjusted multi-objective utility. Every recommendation is
mathematically justified, uncertainty-quantified, governed, explained, and
tracked as an experiment.

## Pipeline

```
 Raw inputs (weather API, ONNX vision, heatmap, farmer, sensors)
        │
 ┌──────▼──────────┐  observation.py — range validation, anomaly detection,
 │ Observation      │  staleness decay, inverse-variance fusion
 └──────┬──────────┘
 ┌──────▼──────────┐  estimation.py + physics.py — FAO-56 water balance prior
 │ State Estimation │  ⊕ scalar Kalman fusion → Estimate(value, σ, conf, evidence)
 └──────┬──────────┘
 ┌──────▼──────────┐  bayes.py — categorical posterior over diseases;
 │ Bayesian Update  │  tempered likelihoods; explicit unknown mass ≥ 2%
 └──────┬──────────┘
 ┌──────▼──────────┐  simulation.py — Monte Carlo digital twin: N samples ×
 │ Simulation       │  7-day physics rollout per action → yield P10/mean/P90
 └──────┬──────────┘
 ┌──────▼──────────┐  decision.py — constraints → Pareto front → utility
 │ Optimize+Decide  │  ranking → HITL tier (auto/review/abstain)
 └──────┬──────────┘
 ┌──────▼──────────┐  explanation.py — exact additive factor attribution,
 │ Explanation      │  evidence provenance, counterfactual deltas
 └──────┬──────────┘
 ┌──────▼──────────┐  governance.py — 6 gates; can downgrade tier or replace
 │ Governance       │  the action with an explicit abstention
 └──────┬──────────┘
 ┌──────▼──────────┐  decision_records / outcome_records — Brier & yield error
 │ Outcome+Learning │  scoring; isotonic recalibration; source-trust updates
 └─────────────────┘
```

Cross-cutting: **reliability.py** wraps every engine call (`run_engine`):
retry → fallback chain → circuit breaker → `EngineOutput{result, confidence,
latency_ms, fallback_used, retry_count, status}`. The orchestrator never
assumes success; degraded engines cap the decision tier at "review".

## Engine contracts (typed interfaces)

| Engine | Input | Output | Failure mode → fallback |
|---|---|---|---|
| Weather | lat, lng | `{daily:[{temp_max,temp_min,rain_prob,...}]}` | API timeout → DB cache (existing) → climatology (`_fallback_weather`) |
| Heatmap | district | int (14-day detections) | DB unavailable → 0 prior, conf 0.30 |
| Estimation | FarmState + weather | Estimates on FarmState | missing obs → physics prior with wide σ |
| Vision (optional) | top-k probs | DiseaseBelief posterior | low image quality → tempered likelihood |
| Simulation | FarmState + actions | SimulatedFuture distributions | deterministic; cannot fail on valid state |
| Optimization | futures + constraints | ranking | no feasible action → abstain |
| Governance | Decision | Decision (possibly abstained) | hard-gate failure → abstain + audit |

## Confidence propagation rules

1. Observations carry source trust × staleness decay as `quality`.
2. Fusion: inverse-variance weighting; σ shrinks with agreeing sources.
3. Kalman update: posterior precision = prior + observation precision.
4. Derived estimates propagate σ through local sensitivity (∂stress/∂moisture).
5. Fallbacks multiply engine confidence by 0.75 per level.
6. Decision confidence = 0.55·min(state confidences) + 0.45·utility-margin score.
7. Bayes confidence uses top-1/top-2 margin minus unknown mass — never the raw
   top probability alone.

## Mathematical models

- **ET0:** Hargreaves–Samani (FAO-56 eq. 52) — chosen over Penman-Monteith
  because it needs only Tmax/Tmin/latitude (reliably available rurally) at
  ~15% weekly-budget accuracy. Extraterrestrial radiation per FAO-56 eq. 21.
- **Water balance:** TAW = AWC(soil) × root depth(stage); daily step
  Δstorage = η·(rain + irrigation) − Kc·ET0, bounded [0, field capacity].
- **Yield response:** FAO-33 style linear Ky penalty on stress-days plus
  expected disease loss Σ pᵢ·lossᵢ.
- **Disease posterior:** P(d|e) ∝ P(d)·L(e|d)^τ with channel trust τ and
  image-quality tempering; unknown mass floor 0.02.
- **Utility:** w·[yield, profit] − w·[risk, water] − λ·Var(profit) −
  tail·(mean − P10). Exact additive attribution ⇒ explanation has zero
  approximation error.
- **Recalibration:** pooled-adjacent-violators isotonic regression on
  (predicted, observed) pairs once ≥30 outcomes exist.

## Computational complexity

Decision request: O(A·N·H) = 4 actions × 300 samples × 7 days ≈ 8,400
water-balance steps ≈ <30 ms CPU. Weather is the latency floor (cached: ~5 ms;
API: ~300 ms). Fits the existing <2 s SLO with wide margin.

## Extensibility points

- New actions: extend `simulation.candidate_actions` (fertilizer, spray-timing
  decisions reuse the identical pipeline).
- New observation sources (IMD, Sentinel-2 NDVI, CGWB): add a `Source` enum
  entry + trust weight; fusion/estimation are source-agnostic.
- New objectives: add a term to `UtilityWeights` + `factor_attribution` —
  attribution stays exact.
- Per-region weight calibration: learned from `outcome_records` (roadmap).

## Reuse map (nothing rewritten)

- `AdvisoryService.get_weather_forecast` — weather + its own cache chain.
- `IRRIGATION_SAVING`, `CROP_DATA`, `get_gps` — agronomic constants/geo.
- `onnx_engine.DetectionResult.raw_scores` → `vision_top_k` Bayes input.
- `heatmap_service` data (via `disease_detections`) → regional prior.
- Existing V1–V19 IVR/streaming/B2B stack untouched and passing import checks.
