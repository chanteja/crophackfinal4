"""
network/outbreak.py — regional outbreak detection.

A spatial-temporal spike detector over anonymized disease reports. For each grid
cell × crop × disease it compares the *recent* reporting rate against a *baseline*
rate from the preceding period; a statistically large jump, backed by ≥ k
distinct reporters, is flagged as an outbreak with a severity and confidence.
Because it runs on many farmers' reports, it sees an outbreak forming days before
any single farm could — the collective early-warning system.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from typing import Any, Optional

from network.contributions import SignalType
from network.privacy import K_ANON
from network.repository import NetworkRepo, OutbreakEvent

SPIKE_RATIO = 2.0            # recent rate ≥ 2× baseline → candidate
MIN_RECENT = K_ANON         # need ≥ k distinct reporters to declare


class OutbreakDetector:
    def __init__(self, repo: NetworkRepo, *, k: int = K_ANON) -> None:
        self.repo = repo
        self.k = k

    def detect(self, *, crop: Optional[str] = None, window_days: float = 7.0,
               baseline_days: float = 28.0, now: Optional[float] = None
               ) -> list[OutbreakEvent]:
        now = now if now is not None else time.time()
        recent_start = now - window_days * 86400
        base_start = now - (window_days + baseline_days) * 86400
        events: list[OutbreakEvent] = []

        # group reports by (cell, crop, disease)
        recent = self._group(self.repo.contributions(
            signal_type=SignalType.DISEASE_REPORT, since=recent_start), crop, now)
        baseline_all = self._group(self.repo.contributions(
            signal_type=SignalType.DISEASE_REPORT, since=base_start),
            crop, recent_start)   # reports strictly before the recent window

        for key, info in recent.items():
            cell, cr, dz = key
            n_recent = len(info["tokens"])
            if n_recent < self.k:
                continue
            recent_rate = n_recent / window_days
            base = baseline_all.get(key, {"tokens": set()})
            base_rate = max(len(base["tokens"]) / baseline_days, 1e-6)
            ratio = recent_rate / base_rate
            if ratio >= SPIKE_RATIO:
                severity = round(sum(info["sev"]) / len(info["sev"]), 3) \
                    if info["sev"] else 0.5
                confidence = round(min(0.99, 0.5 + 0.15 * math.log(ratio)
                                       + 0.02 * n_recent), 3)
                events.append(OutbreakEvent(
                    cell=cell, crop=cr, disease=dz, severity=severity,
                    n_reports=n_recent, rate=round(recent_rate, 3),
                    baseline=round(base_rate, 3), confidence=confidence,
                    detected_at=now))
        events.sort(key=lambda e: e.confidence, reverse=True)
        for e in events:
            self.repo.add_outbreak(e)
        return events

    @staticmethod
    def _group(contribs, crop_filter, upper_ts):
        g: dict[tuple, dict] = defaultdict(lambda: {"tokens": set(), "sev": []})
        for c in contribs:
            if c.ts >= upper_ts:
                continue
            if crop_filter and c.crop != crop_filter:
                continue
            dz = c.payload.get("disease")
            if not dz:
                continue
            key = (c.cell, c.crop, dz)
            g[key]["tokens"].add(c.token)
            if c.payload.get("severity") is not None:
                g[key]["sev"].append(float(c.payload["severity"]))
        return g
