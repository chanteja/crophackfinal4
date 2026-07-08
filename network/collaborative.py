"""
network/collaborative.py — collaborative (peer-outcome) recommendations.

"Farmers near you, growing what you grow, who did X — here's how it worked out."
Aggregates anonymized ACTION_OUTCOME contributions by action into a mean reward
across *distinct* peers, gated by k-anonymity and DP-noised. If the local cell is
too sparse it widens to the neighbouring cells (still privacy-gated), so advice
degrades gracefully from hyper-local to regional rather than disappearing.
"""

from __future__ import annotations

import random
import time
from collections import defaultdict
from typing import Any, Optional

from network.contributions import SignalType
from network.privacy import K_ANON, cell_neighbors, release_mean
from network.repository import NetworkRepo


class CollaborativeRecommender:
    def __init__(self, repo: NetworkRepo, *, k: int = K_ANON,
                 rng: Optional[random.Random] = None) -> None:
        self.repo = repo
        self.k = k
        self.rng = rng

    def recommend(self, cell: str, crop: str, *, window_days: float = 60.0,
                  widen: bool = True) -> dict[str, Any]:
        scope = "cell"
        recs = self._aggregate([cell], crop, window_days)
        if not recs and widen:                          # widen to the region
            scope = "region"
            recs = self._aggregate([cell] + cell_neighbors(cell), crop, window_days)
        recs.sort(key=lambda r: r["mean_reward"], reverse=True)
        return {"cell": cell, "crop": crop, "scope": scope,
                "recommendations": recs,
                "best_action": recs[0]["action"] if recs else None}

    def _aggregate(self, cells: list[str], crop: str, window_days: float) -> list[dict]:
        since = time.time() - window_days * 86400
        by_action: dict[str, dict] = defaultdict(lambda: defaultdict(list))
        for cell in cells:
            for c in self.repo.contributions(cell=cell, crop=crop,
                                             signal_type=SignalType.ACTION_OUTCOME,
                                             since=since):
                a = c.payload.get("action")
                r = c.payload.get("reward")
                if a is not None and r is not None:
                    by_action[a][c.token].append(float(r))
        out = []
        for action, per_token in by_action.items():
            n = len(per_token)
            if n < self.k:                              # k-anonymity gate
                continue
            token_means = [sum(v) / len(v) for v in per_token.values()]
            true_mean = sum(token_means) / len(token_means)
            rel = release_mean(true_mean, n, value_range=1.0, k=self.k, rng=self.rng)
            out.append({"action": action, "peer_count": n,
                        "mean_reward": rel.value})
        return out
