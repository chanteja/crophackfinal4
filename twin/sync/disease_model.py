"""
twin/sync/disease_model.py — continuous disease-progression model.

Between measurements the twin does not freeze disease at its last observed
severity — it *progresses* it. We use a logistic epidemic (SI-type) model:

    ds/dt = r · C(weather) · s · (1 − s)

where s ∈ [0,1] is infection severity and C is a conduciveness index driven by
humidity, leaf wetness (recent rain), and temperature being in the pathogen's
favourable band. Integrated with daily Euler steps between the last update and
``to_t``. This is what makes "disease progression" a live, forward-moving
channel rather than a stale label.
"""

from __future__ import annotations

import math

BASE_RATE = 0.35            # per-day intrinsic growth under fully conducive weather
_SEED = 0.02               # minimum severity once any disease is suspected


def conducive_index(*, humidity_pct: float, temp_c: float,
                    rain_prob_pct: float) -> float:
    """Weather conduciveness ∈ [0,1] for foliar fungal/bacterial disease."""
    # humidity: rises sharply above ~70%
    h = max(0.0, min(1.0, (humidity_pct - 60.0) / 35.0))
    # temperature: Gaussian bump centred on 25°C (favourable band ~18–32°C)
    t = math.exp(-((temp_c - 25.0) ** 2) / (2 * 6.0 ** 2))
    # leaf wetness proxy from rain probability
    w = max(0.0, min(1.0, rain_prob_pct / 100.0))
    return round(max(0.0, min(1.0, 0.5 * h + 0.3 * t + 0.2 * w)), 4)


def advance_disease(severity: float, *, from_t: float, to_t: float,
                    humidity_pct: float, temp_c: float, rain_prob_pct: float,
                    rate: float = BASE_RATE) -> float:
    """Integrate the logistic model forward from ``from_t`` to ``to_t``."""
    days = max(0.0, (to_t - from_t) / 86400.0)
    if days <= 0:
        return severity
    s = max(_SEED, min(0.999, severity)) if severity > 0 else 0.0
    c = conducive_index(humidity_pct=humidity_pct, temp_c=temp_c,
                        rain_prob_pct=rain_prob_pct)
    # daily Euler steps (stable for r·C·dt << 1)
    steps = max(1, int(math.ceil(days)))
    dt = days / steps
    for _ in range(steps):
        s = s + rate * c * s * (1.0 - s) * dt
        s = max(0.0, min(0.999, s))
    return round(s, 4)
