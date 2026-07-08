# CHANGES V29 — Scientific Validation Framework

Adds a rigorous validation layer: reproducible benchmarks, a full metric suite,
field trials with significance testing, and auto-generated dashboards/reports.
Fully additive; no existing API changed. See `VALIDATION_FRAMEWORK.md`.

## New package `validation/`
- **metrics/** — classification (precision/recall/F1/confusion), calibration
  (ECE/MCE/Brier/reliability + confidence calibration), regression
  (MAE/RMSE/R²/bias), agronomic (yield improvement, water savings, ROI with CIs).
- **stats.py** — Welch t-test with exact p-values via the incomplete beta
  function (no scipy).
- **datasets.py** — 4 seeded, reproducible benchmarks; physical labels from the
  causal SCM.
- **evaluation.py** — EvaluationEngine (predictor × benchmark → metric report).
- **field_trial.py** — treatment/control trials, randomisation, significance.
- **report.py / dashboard.py** — auto Markdown/HTML reports and self-contained
  HTML dashboards (inline SVG: reliability diagram, confusion heatmap, impact bars).
- **service.py** — `ValidationService.full_validation()` runs everything and
  writes `validation_report.md` + `validation_dashboard.html`.

## APIs (additive) — `/api/v1/validation`
`benchmarks`, `evaluate`, `field-trial`, `run`, `report`, `dashboard`.

No new DB tables — validation runs on demand from reproducible benchmarks.

## Generated artifacts
`validation/reports/validation_dashboard.html` and `validation_report.md` are
produced automatically by `full_validation()`.

## Tests
`tests/test_v29_validation.py` — 13 tests (metric correctness vs hand values,
calibration, agronomic metrics, Welch significance, reproducible benchmarks,
evaluation engine, field-trial significance, report/dashboard generation). Full
suite: **162/162 passing**.
