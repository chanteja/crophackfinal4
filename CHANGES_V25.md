# CHANGES V25 — Causal AI

Upgrades the reasoning engine from **predictive** to **causal**: it now answers
*why*, *what caused this*, and *what would happen if we acted differently*. Fully
additive; no existing API changed. See `CAUSAL_AI.md`.

## New package `causal/`
- **graph.py** — Cause Graph (DAG): ancestry, directed + backdoor paths, d-separation.
- **scm.py** — additive-noise Structural Causal Model: `evaluate`, `do()`,
  `abduct`, `counterfactual` (Pearl's three rungs).
- **scm_agri.py** — the agronomic SCM with physics-grounded structural equations
  (ET₀, water balance, nutrient/disease/yield), reusing `intelligence.physics`.
- **intervention.py** — Intervention Analysis (do-comparisons, dose-response, optimal dose).
- **counterfactual.py** — Counterfactual Reasoning (abduction→action→prediction + narrative).
- **effects.py** — Treatment Effect Estimation (model-based ATE/CATE + data-based
  backdoor adjustment; identifiability via the cause graph).
- **rootcause.py** — Root Cause Analysis (counterfactual repair attribution, but-for cause).
- **queries.py** — why / what-caused / what-if-irrigation / what-if-fertilizer-delay.
- **service.py** — `CausalEngine` composition root + twin/FarmState context builders.

## APIs (additive) — `/api/v1/causal`
`graph`, `predict`, `why`, `what-caused`, `what-if/irrigation`,
`what-if/fertilizer-delay`, `root-cause`, `effect`, `{farm_id}/why-from-twin`.

No new DB tables — the engine is model-based (mechanistic), nothing to persist.

## Tests
`tests/test_v25_causal.py` — 15 tests (graph + d-separation, SCM consistency,
abduction, do-operator, dose-response monotonicity, ATE + backdoor confounding
adjustment, root-cause attribution, the four product questions). Full suite:
**110/110 passing**.
