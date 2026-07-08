"""
network/service.py — NetworkIntelligence composition root.

The flywheel: every farmer ``contribute``s an anonymized signal; that improves
the cell's aggregates, outbreak surveillance, peer recommendations and diffused
knowledge; and ``regional_intelligence`` hands all of that back to every farmer
in the cell. More farmers ⇒ sharper collective intelligence for all of them —
the network effect, with privacy enforced structurally at ingest and release.
"""

from __future__ import annotations

import random
import time
from typing import Any, Optional

from network.aggregation import Aggregator
from network.collaborative import CollaborativeRecommender
from network.contributions import SignalType, make_contribution
from network.crop_intel import RegionalCropIntelligence
from network.diffusion import KnowledgeDiffusion
from network.outbreak import OutbreakDetector
from network.privacy import geocell
from network.propagation import DiseasePropagation
from network.repository import InMemoryNetworkRepo, NetworkRepo


class NetworkIntelligence:
    def __init__(self, repo: Optional[NetworkRepo] = None,
                 rng: Optional[random.Random] = None) -> None:
        self.repo = repo or InMemoryNetworkRepo()
        self.agg = Aggregator(self.repo, rng=rng)
        self.crop_intel = RegionalCropIntelligence(self.repo, self.agg)
        self.outbreak = OutbreakDetector(self.repo)
        self.propagation = DiseasePropagation(self.repo)
        self.collab = CollaborativeRecommender(self.repo, rng=rng)
        self.diffusion = KnowledgeDiffusion(self.repo)

    # ── contribution (every farmer improves the platform) ─────────────────
    def contribute(self, farmer_id: str, lat: float, lng: float, crop: str,
                   signal_type: SignalType, *, value: Optional[float] = None,
                   payload: Optional[dict] = None,
                   ts: Optional[float] = None) -> dict[str, Any]:
        c = make_contribution(farmer_id, lat, lng, crop, signal_type,
                              value=value, payload=payload, ts=ts)
        self.repo.add_contribution(c)
        return {"accepted": True, "cell": c.cell, "token": c.token,
                "signal": signal_type.value}   # token is anonymized, not the id

    # convenience adapters used by existing pipelines (additive)
    def report_disease(self, farmer_id, lat, lng, crop, disease, severity=0.5, ts=None):
        return self.contribute(farmer_id, lat, lng, crop, SignalType.DISEASE_REPORT,
                               payload={"disease": disease, "severity": severity}, ts=ts)

    def report_action_outcome(self, farmer_id, lat, lng, crop, action, reward, ts=None):
        return self.contribute(farmer_id, lat, lng, crop, SignalType.ACTION_OUTCOME,
                               payload={"action": action, "reward": reward}, ts=ts)

    # ── intelligence flowing back to farmers ──────────────────────────────
    def regional_intelligence(self, lat: float, lng: float, crop: str) -> dict[str, Any]:
        cell = geocell(lat, lng)
        active = [e for e in self.repo.outbreaks()
                  if e.cell == cell and e.crop == crop]
        return {
            "cell": cell, "crop": crop,
            "crop_intelligence": self.crop_intel.report(cell, crop),
            "active_outbreaks": [self._ob(e) for e in active],
            "collaborative": self.collab.recommend(cell, crop),
            "inherited_knowledge": self.diffusion.knowledge_for(cell),
        }

    def detect_outbreaks(self, crop: Optional[str] = None, *,
                         diffuse: bool = True, now: Optional[float] = None
                         ) -> dict[str, Any]:
        events = self.outbreak.detect(crop=crop, now=now)
        alerts = []
        if diffuse:
            for e in events:
                preds = self.propagation.predict(e)
                if preds:
                    alerts.append(self.diffusion.diffuse_alert(e, preds).id)
        return {"outbreaks": [self._ob(e) for e in events], "alerts_diffused": alerts}

    def predict_propagation(self, outbreak_id: str, **kw) -> list[dict]:
        e = next((o for o in self.repo.outbreaks() if o.id == outbreak_id), None)
        if e is None:
            return []
        return [p.__dict__ for p in self.propagation.predict(e, **kw)]

    def diffuse_knowledge(self, crop: Optional[str] = None) -> list[str]:
        return [k.id for k in self.diffusion.diffuse_practices(crop=crop)]

    def network_stats(self) -> dict[str, Any]:
        contribs = self.repo.contributions()
        return {"contributors": len({c.token for c in contribs}),
                "contributions": len(contribs),
                "cells_covered": len(self.repo.cells()),
                "outbreaks_detected": len(self.repo.outbreaks()),
                "knowledge_items": len(self.repo.knowledge())}

    @staticmethod
    def _ob(e) -> dict[str, Any]:
        return {"id": e.id, "cell": e.cell, "crop": e.crop, "disease": e.disease,
                "severity": e.severity, "n_reports": e.n_reports,
                "confidence": e.confidence, "rate": e.rate, "baseline": e.baseline}
