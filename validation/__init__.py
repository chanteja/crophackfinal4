"""
validation/ — CropDoctor Scientific Validation Framework (V29).

Turns "we think it works" into "here is the evidence". Provides reproducible
benchmark datasets, an evaluation engine, controlled field-trial support with
statistical significance, and the full metric suite — precision / recall / F1,
confidence calibration (ECE/Brier/reliability), and agronomic impact (yield
improvement, water savings, ROI) — then generates dashboards and reports
automatically.

Components:
    metrics/            classification · calibration · regression · agronomic
    datasets.py         reproducible benchmark datasets (curated + SCM-synthesised)
    evaluation.py       EvaluationEngine — predictor × dataset → metric report
    field_trial.py      treatment/control trials + Welch t-test significance
    report.py           auto Markdown/HTML reports
    dashboard.py        auto self-contained HTML dashboard (inline SVG charts)
    service.py          ValidationService composition root

Dependency-light (numpy; sklearn optional for cross-checks), unit-testable, and
additive — no existing API changes. Reuses the causal SCM for reproducible,
mechanism-grounded benchmark labels.
"""

__version__ = "29.0.0"
