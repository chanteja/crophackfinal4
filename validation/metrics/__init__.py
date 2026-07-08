"""Metric suites for scientific validation."""
from validation.metrics.classification import classification_report, confusion_matrix
from validation.metrics.calibration import calibration_report, ece, brier_score
from validation.metrics.regression import regression_report
from validation.metrics.agronomic import (yield_improvement, water_savings, roi,
                                          agronomic_report)

__all__ = ["classification_report", "confusion_matrix", "calibration_report",
           "ece", "brier_score", "regression_report", "yield_improvement",
           "water_savings", "roi", "agronomic_report"]
