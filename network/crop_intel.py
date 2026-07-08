"""
network/crop_intel.py — regional crop intelligence.

A privacy-preserving snapshot of how a crop is faring across a region cell:
how many farmers are active, mean stress and yield outlook, which diseases are
circulating, and which actions peers found to work. Everything is drawn from the
aggregator, so nothing that fails k-anonymity is ever shown. This is the
"regional crop intelligence" that only exists because many farmers contribute.
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Optional

from network.aggregation import Aggregator
from network.contributions import SignalType
from network.repository import NetworkRepo


class RegionalCropIntelligence:
    def __init__(self, repo: NetworkRepo, aggregator: Aggregator) -> None:
        self.repo = repo
        self.agg = aggregator

    def report(self, cell: str, crop: str, *, window_days: float = 21.0
               ) -> dict[str, Any]:
        stress = self.agg.signal_mean(cell, crop, SignalType.STRESS,
                                      window_days=window_days)
        yield_ = self.agg.signal_mean(cell, crop, SignalType.YIELD,
                                      window_days=window_days)
        disease = self.agg.disease_incidence(cell, crop, window_days=window_days)
        n = disease.get("n_contributors", 0)
        return {
            "cell": cell, "crop": crop, "window_days": window_days,
            "active_farmers": n,
            "sufficient_data": n >= self.agg.k,
            "mean_stress": None if stress.get("suppressed") else stress.get("mean"),
            "yield_outlook": None if yield_.get("suppressed") else yield_.get("mean"),
            "circulating_diseases": disease.get("incidence", {}),
            "top_practices": self._top_practices(cell, crop, window_days),
        }

    def _top_practices(self, cell: str, crop: str, window_days: float) -> list[dict]:
        since = time.time() - window_days * 86400
        practices = self.repo.contributions(cell=cell, crop=crop,
                                            signal_type=SignalType.PRACTICE, since=since)
        agg: dict[str, dict] = defaultdict(lambda: {"worked": set(), "tried": set()})
        for c in practices:
            name = c.payload.get("practice")
            if not name:
                continue
            agg[name]["tried"].add(c.token)
            if c.payload.get("worked"):
                agg[name]["worked"].add(c.token)
        rows = []
        for name, s in agg.items():
            tried = len(s["tried"])
            if tried >= self.agg.k:                      # k-anonymity on practices too
                rows.append({"practice": name, "adopters": tried,
                             "success_rate": round(len(s["worked"]) / tried, 3)})
        rows.sort(key=lambda r: (r["success_rate"], r["adopters"]), reverse=True)
        return rows[:5]
