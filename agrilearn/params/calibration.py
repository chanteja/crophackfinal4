"""
agrilearn/params/calibration.py — probability calibration wrapper.

Wraps the V20 isotonic recalibrator (intelligence.learning.fit_isotonic /
calibrate) behind a small object so the outcome-intelligence layer can fit it
from (predicted, observed) pairs and persist the knots as a learned parameter.
Optionally uses scikit-learn's IsotonicRegression when available (smoother,
handles ties better); falls back to the stdlib PAV implementation otherwise.
"""

from __future__ import annotations

from intelligence import learning

try:  # optional lightweight ML stack
    from sklearn.isotonic import IsotonicRegression  # type: ignore
    _HAVE_SKLEARN = True
except Exception:  # pragma: no cover
    _HAVE_SKLEARN = False


class IsotonicCalibrator:
    MIN_SAMPLES = learning.MIN_CALIBRATION_SAMPLES

    def __init__(self, knots: list | None = None) -> None:
        self.knots = knots or []

    def fit(self, pairs: list[tuple[float, float]]) -> "IsotonicCalibrator":
        if len(pairs) < self.MIN_SAMPLES:
            self.knots = []
            return self
        if _HAVE_SKLEARN:
            xs = [p for p, _ in pairs]
            ys = [y for _, y in pairs]
            ir = IsotonicRegression(out_of_bounds="clip", y_min=0.01, y_max=0.99)
            ir.fit(xs, ys)
            grid = [i / 20 for i in range(21)]
            self.knots = [(x, round(float(ir.predict([x])[0]), 4)) for x in grid]
        else:
            self.knots = learning.fit_isotonic(pairs)
        return self

    def calibrate(self, prob: float) -> float:
        return learning.calibrate(prob, self.knots)
