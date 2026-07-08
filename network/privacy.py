"""
network/privacy.py — privacy-preserving aggregation primitives.

Three defences, applied in order:

  1. Spatial cloaking  — a farmer's precise lat/lng is quantised to a coarse grid
     cell (default ~25 km) before anything is stored, so location alone can't
     re-identify a farm.
  2. Anonymized tokens — the farmer id is replaced by a salted one-way hash. It
     is stable (so we can count *distinct* contributors) but irreversible (we
     never learn who they are).
  3. k-anonymity + differential privacy — an aggregate is released only when it
     is backed by ≥ k distinct contributors, and released counts/means carry
     calibrated Laplace noise so a single farmer's presence can't be inferred.
"""

from __future__ import annotations

import hashlib
import math
import os
import random
from dataclasses import dataclass
from typing import Optional

DEFAULT_CELL_DEG = 0.25          # ~25 km grid
K_ANON = 5                       # minimum distinct contributors to release
DP_EPSILON = 1.0                 # differential-privacy budget (per release)
_SALT = os.getenv("NETWORK_SALT", "cropdoctor-network-v28")


def anon_token(farmer_id: str) -> str:
    """Stable, irreversible pseudonym for a farmer (salted SHA-256, truncated)."""
    return hashlib.sha256(f"{_SALT}:{farmer_id}".encode()).hexdigest()[:16]


def geocell(lat: float, lng: float, cell_deg: float = DEFAULT_CELL_DEG) -> str:
    """Quantise a coordinate to a coarse grid cell id (spatial cloaking)."""
    qlat = math.floor(lat / cell_deg) * cell_deg
    qlng = math.floor(lng / cell_deg) * cell_deg
    return f"{qlat:.2f}:{qlng:.2f}"


def cell_center(cell: str) -> tuple[float, float]:
    a, b = cell.split(":")
    return (float(a) + DEFAULT_CELL_DEG / 2, float(b) + DEFAULT_CELL_DEG / 2)


def cell_neighbors(cell: str, cell_deg: float = DEFAULT_CELL_DEG) -> list[str]:
    a, b = (float(x) for x in cell.split(":"))
    out = []
    for da in (-cell_deg, 0.0, cell_deg):
        for db in (-cell_deg, 0.0, cell_deg):
            if da == 0.0 and db == 0.0:
                continue
            out.append(f"{a + da:.2f}:{b + db:.2f}")
    return out


def haversine_km(c1: str, c2: str) -> float:
    (la1, lo1), (la2, lo2) = cell_center(c1), cell_center(c2)
    r = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    dp = math.radians(la2 - la1)
    dl = math.radians(lo2 - lo1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def laplace(scale: float, rng: Optional[random.Random] = None) -> float:
    rng = rng or random
    u = rng.random() - 0.5
    return -scale * math.copysign(1.0, u) * math.log(1 - 2 * abs(u))


@dataclass
class Released:
    value: float
    suppressed: bool
    n_contributors: int
    noised: bool


def release_count(true_count: int, n_contributors: int, *, k: int = K_ANON,
                  epsilon: float = DP_EPSILON,
                  rng: Optional[random.Random] = None) -> Released:
    """k-anonymity gate + Laplace DP on a count (sensitivity 1)."""
    if n_contributors < k:
        return Released(0.0, True, n_contributors, False)
    noisy = max(0.0, true_count + laplace(1.0 / max(epsilon, 1e-6), rng))
    return Released(round(noisy, 2), False, n_contributors, True)


def release_mean(true_mean: float, n_contributors: int, *, value_range: float = 1.0,
                 k: int = K_ANON, epsilon: float = DP_EPSILON,
                 rng: Optional[random.Random] = None) -> Released:
    """k-anonymity gate + Laplace DP on a mean (sensitivity range/n)."""
    if n_contributors < k:
        return Released(0.0, True, n_contributors, False)
    sensitivity = value_range / n_contributors
    noisy = true_mean + laplace(sensitivity / max(epsilon, 1e-6), rng)
    return Released(round(noisy, 4), False, n_contributors, True)
