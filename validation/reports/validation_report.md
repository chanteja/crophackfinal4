# CropDoctor Validation Report

_Generated 2026-07-07 08:27 UTC_

## Summary

- **yield_prediction:mae**: 0.0610
- **yield_prediction:r2**: 0.6510
- **irrigation_decision:accuracy**: 0.2700
- **irrigation_decision:macro_f1**: 0.1751
- **disease_classification:accuracy**: 0.9325
- **disease_classification:macro_f1**: 0.8950
- **calibration:ece**: 0.0420
- **calibration:brier**: 0.1595
- **field_trial:yield_uplift_pct**: 4.9300

## Benchmark: `yield_prediction` (regression, n=400)

- MAE: **0.0610**  ·  RMSE: 0.0818  ·  R²: 0.6510  ·  bias: -0.0375

## Benchmark: `irrigation_decision` (classification, n=300)

- Accuracy: **0.2700**  ·  Macro-F1: **0.1751**  ·  Weighted-F1: 0.3887

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| no_irrigation | 0.0000 | 0.0000 | 0.0000 | 8 |
| irrigate_half | 0.0330 | 0.0536 | 0.0408 | 56 |
| irrigate_today | 0.9070 | 0.3305 | 0.4845 | 236 |

## Benchmark: `disease_classification` (classification, n=400)

- Accuracy: **0.9325**  ·  Macro-F1: **0.8950**  ·  Weighted-F1: 0.9302

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Late Blight | 0.9773 | 0.8958 | 0.9348 | 48 |
| Blast | 0.9643 | 0.7105 | 0.8182 | 38 |
| Rust | 0.9020 | 0.8364 | 0.8679 | 55 |
| Healthy | 0.9278 | 0.9923 | 0.9590 | 259 |

## Benchmark: `calibration` (calibration, n=600)

- ECE: **0.0420**  ·  MCE: 0.1637  ·  Brier: 0.1595
- Mean confidence 0.5067 vs observed accuracy 0.5083

## Field Trial: simulated-kharif

- Plots: 140 treatment / 140 control

- **Yield improvement: 4.93%** (95% CI [0.0145, 0.0662]), p=0.0025 — significant (p<0.05)
- **Water savings: 3.00%** (3035 L/plot), ns
- **ROI: 553.7%** (net ₹1661/plot)
