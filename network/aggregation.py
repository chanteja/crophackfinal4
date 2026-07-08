"""
network/aggregation.py — privacy-preserving spatial-temporal aggregation.

Rolls anonymized contributions up to grid-cell × crop × signal, and releases
statistics ONLY through the privacy gate: a figure is emitted only when ≥ k
distinct contributors back it, and it carries Laplace differential-privacy noise.
Counts are over *distinct tokens*, never rows, so one chatty farmer can't inflate
an aggregate or be singled out.
"""

from __future__ import annotations

import random
import time
from collections import defaultdict
from typing import Any, Optional

from network.contributions import SignalType
from network.privacy import K_ANON, release_count, release_mean
from network.repository import NetworkRepo


class Aggregator:
    def __init__(self, repo: NetworkRepo, *, k: int = K_ANON,
                 rng: Optional[random.Random] = None) -> None:
        self.repo = repo
        self.k = k
        self.rng = rng

    def _distinct(self, contribs) -> int:
        return len({c.token for c in contribs})

    def disease_incidence(self, cell: str, crop: str, *, window_days: float = 21.0
                          ) -> dict[str, Any]:
        since = time.time() - window_days * 86400
        all_c = self.repo.contributions(cell=cell, crop=crop, since=since)
        n_total = self._distinct(all_c)
        reports = self.repo.contributions(cell=cell, crop=crop,
                                          signal_type=SignalType.DISEASE_REPORT,
                                          since=since)
        by_disease: dict[str, set] = defaultdict(set)
        for c in reports:
            dz = c.payload.get("disease")
            if dz:
                by_disease[dz].add(c.token)
        out: dict[str, Any] = {"cell": cell, "crop": crop,
                               "n_contributors": n_total, "incidence": {}}
        if n_total < self.k:
            out["suppressed"] = True
            return out
        for dz, tokens in by_disease.items():
            rel = release_count(len(tokens), n_total, k=self.k, rng=self.rng)
            if not rel.suppressed:
                out["incidence"][dz] = {"reporting_farmers": rel.value,
                                        "rate": round(rel.value / max(n_total, 1), 4)}
        return out

    def signal_mean(self, cell: str, crop: str, signal_type: SignalType, *,
                    window_days: float = 21.0, value_range: float = 1.0) -> dict[str, Any]:
        since = time.time() - window_days * 86400
        contribs = self.repo.contributions(cell=cell, crop=crop,
                                            signal_type=signal_type, since=since)
        vals = [(c.token, c.value) for c in contribs if c.value is not None]
        n = len({t for t, _ in vals})
        if n < self.k or not vals:
            return {"cell": cell, "crop": crop, "signal": signal_type.value,
                    "n_contributors": n, "suppressed": n < self.k}
        # per-token mean first (one vote per farmer), then across farmers
        per_token: dict[str, list] = defaultdict(list)
        for t, v in vals:
            per_token[t].append(v)
        token_means = [sum(v) / len(v) for v in per_token.values()]
        true_mean = sum(token_means) / len(token_means)
        rel = release_mean(true_mean, n, value_range=value_range, k=self.k, rng=self.rng)
        return {"cell": cell, "crop": crop, "signal": signal_type.value,
                "n_contributors": n, "mean": rel.value, "suppressed": False}
