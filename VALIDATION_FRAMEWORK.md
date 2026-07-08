# SCIENTIFIC VALIDATION FRAMEWORK — CropDoctor V29

> Evidence, not assertion. Reproducible benchmarks, a full metric suite,
> controlled field trials with significance testing, and **auto-generated
> dashboards and reports** — so every model version can be measured, compared,
> and defended.

Fully additive: no V1–V28 API or behaviour changes.

---

## 1. Components

| Deliverable | Module | What it does |
|---|---|---|
| **Benchmark datasets** | `datasets.py` | 4 seeded, reproducible benchmarks; physical labels from the causal SCM |
| **Evaluation engine** | `evaluation.py` | runs any predictor × benchmark → the right metric report |
| **Precision / Recall / F1** | `metrics/classification.py` | multi-class confusion, per-class + macro/micro/weighted |
| **Calibration** | `metrics/calibration.py` | ECE, MCE, Brier, reliability diagram |
| **Confidence calibration** | `metrics/calibration.py` | mean confidence vs observed accuracy |
| **Yield / Water / ROI** | `metrics/agronomic.py` | uplift, savings, return-on-investment with 95% CIs |
| **Field-trial support** | `field_trial.py` + `stats.py` | treatment/control, randomisation, **Welch t-test** p-values |
| **Auto reports** | `report.py` | Markdown + HTML |
| **Auto dashboards** | `dashboard.py` | self-contained HTML with inline-SVG charts |

Regression metrics (`metrics/regression.py`: MAE/RMSE/R²/bias) cover yield
point-forecasts.

---

## 2. Reproducible, mechanism-grounded benchmarks

| Benchmark | Task | Labels from |
|---|---|---|
| `yield_prediction` | regression | causal SCM yield |
| `irrigation_decision` | classification | SCM-optimal action per context |
| `disease_classification` | classification | weather-regime rules (+ label noise) |
| `calibration` | calibration | known miscalibration generator |

Because the physical labels come from the causal SCM, ground truth is
reproducible and mechanism-grounded rather than hand-labelled — the tests confirm
byte-identical datasets for a given seed.

---

## 3. Significance, done properly

Field trials use **Welch's unequal-variance t-test** with an exact two-sided
p-value from the Student-t distribution (regularized incomplete beta, no scipy).
Impact claims carry both a 95% CI and a p-value, and the framework **refuses to
overclaim**: a small effect at low n is reported as "not yet significant".

---

## 4. Auto-generated artifacts

`ValidationService.full_validation()` runs every benchmark on the platform's
predictors, runs a mechanism-grounded field trial (treatment = economic-optimal
precision irrigation vs control = habitual over-irrigation, outcomes from the
SCM), and writes:

- **`validation_report.md`** — headline findings, per-benchmark metric tables,
  calibration summary, field-trial impact with significance.
- **`validation_dashboard.html`** — a standalone page (inline SVG) with metric
  cards, a reliability diagram, a confusion-matrix heatmap, and impact bars.

Example run (default predictors, seeded): disease-classification macro-F1 ≈ 0.90,
calibration ECE ≈ 0.04, yield-prediction R² ≈ 0.65 (foundation model vs SCM), and
a field trial showing a small, significance-tested yield uplift with water savings
and positive ROI. The weak moisture-only irrigation baseline scores low F1 — the
framework *distinguishes model quality* rather than rubber-stamping.

---

## 5. APIs (`/api/v1/validation/*`, additive)

| Method & path | Purpose |
|---|---|
| `GET  /benchmarks` | list available benchmarks |
| `POST /evaluate` | metrics for supplied predictions (classification/regression/calibration) |
| `POST /field-trial` | analyse treatment/control plots (uplift + p-values) |
| `POST /run` | full auto-validation → results bundle |
| `POST /report` | render a Markdown report from a bundle |
| `GET  /dashboard` | live HTML dashboard |

No new DB tables — validation is computed on demand from reproducible benchmarks.

---

## 6. Folder structure (new package)

```
validation/
├── metrics/
│   ├── classification.py   precision · recall · F1 · confusion
│   ├── calibration.py      ECE · MCE · Brier · reliability
│   ├── regression.py       MAE · RMSE · R² · bias
│   └── agronomic.py        yield improvement · water savings · ROI
├── stats.py                Welch t-test + incomplete-beta p-values
├── datasets.py             reproducible SCM-grounded benchmarks
├── evaluation.py           the evaluation engine
├── field_trial.py          treatment/control trials
├── report.py               auto Markdown/HTML reports
├── dashboard.py            auto HTML dashboard (inline SVG)
├── service.py              ValidationService + full_validation()
├── api/                    routes.py
└── reports/                generated validation_dashboard.html + validation_report.md

backend/app/api/v1/__init__.py   validation router registered
tests/test_v29_validation.py     13 tests
```

---

## 7. Guarantees, verified by tests (`test_v29_validation.py`)

- **Metric correctness** — P/R/F1 match hand-computed values; R²/MAE exact
  (`test_precision_recall_f1_known_values`, `test_regression_metrics`).
- **Calibration** — detects over-confidence; low ECE when calibrated
  (`test_calibration_*`).
- **Agronomic impact** — yield/water/ROI with CIs (`test_yield_water_roi_metrics`).
- **Significance** — betai symmetric check; Welch flags real vs null differences
  (`test_betai_and_welch_ttest`).
- **Reproducible benchmarks** — identical datasets per seed (`test_benchmarks_are_reproducible`).
- **Evaluation engine** — scores predictors + calibration sets (`test_evaluation_engine_*`).
- **Field trial** — significant effect detected with CI + p (`test_field_trial_detects_significant_effect`).
- **Auto artifacts** — report + dashboard generated to disk (`test_report_and_dashboard_generation`, `test_full_validation_writes_artifacts`).
- **No regression** — V20–V29 = **162/162 passing**.

Run: `pytest tests/test_v29_validation.py -q`
