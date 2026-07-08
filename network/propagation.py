"""
network/propagation.py — disease propagation prediction.

Given a detected outbreak, predict where it spreads next. A spatial diffusion
model over the grid: neighbouring cells inherit risk that decays with distance,
scaled by the source severity, amplified by weather conduciveness (reusing the
twin's epidemic conduciveness index) and by the susceptible host population
(farmers growing the same crop nearby). Each prediction carries an ETA from a
spread speed, so alerts can pre-empt the front.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

from network.privacy import cell_neighbors, haversine_km
from network.repository import NetworkRepo, OutbreakEvent

SPREAD_KM_PER_DAY = 8.0
DECAY_KM = 30.0


def _conducive(weather: Optional[dict]) -> float:
    if not weather:
        return 0.6
    try:
        from twin.sync.disease_model import conducive_index
        return conducive_index(humidity_pct=weather.get("humidity_pct", 65),
                               temp_c=weather.get("temp_c", 26),
                               rain_prob_pct=weather.get("rain_prob_pct", 40))
    except Exception:
        return 0.6


@dataclass
class SpreadPrediction:
    from_cell: str
    to_cell: str
    disease: str
    crop: str
    risk: float
    distance_km: float
    eta_days: float


class DiseasePropagation:
    def __init__(self, repo: NetworkRepo) -> None:
        self.repo = repo

    def predict(self, outbreak: OutbreakEvent, *, horizon_days: float = 14.0,
                weather_by_cell: Optional[dict[str, dict]] = None,
                rings: int = 2) -> list[SpreadPrediction]:
        weather_by_cell = weather_by_cell or {}
        seen = {outbreak.cell}
        frontier = [outbreak.cell]
        preds: list[SpreadPrediction] = []
        for _ in range(rings):
            nxt = []
            for cell in frontier:
                for nb in cell_neighbors(nb_source := cell):
                    if nb in seen:
                        continue
                    seen.add(nb)
                    nxt.append(nb)
                    dist = haversine_km(outbreak.cell, nb)
                    eta = dist / SPREAD_KM_PER_DAY
                    if eta > horizon_days:
                        continue
                    conducive = _conducive(weather_by_cell.get(nb))
                    susceptibility = self._susceptibility(nb, outbreak.crop)
                    risk = (outbreak.severity * outbreak.confidence
                            * math.exp(-dist / DECAY_KM) * conducive * susceptibility)
                    if risk >= 0.02:
                        preds.append(SpreadPrediction(
                            from_cell=outbreak.cell, to_cell=nb,
                            disease=outbreak.disease, crop=outbreak.crop,
                            risk=round(min(0.99, risk), 4),
                            distance_km=round(dist, 1), eta_days=round(eta, 1)))
            frontier = nxt
        preds.sort(key=lambda p: p.risk, reverse=True)
        return preds

    def _susceptibility(self, cell: str, crop: str) -> float:
        """More host farmers of the same crop nearby → higher susceptibility."""
        n = len({c.token for c in self.repo.contributions(cell=cell, crop=crop)})
        if n == 0:
            return 0.5                      # unknown host density → neutral prior
        return min(1.0, 0.4 + 0.1 * n)
