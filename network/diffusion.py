"""
network/diffusion.py — knowledge diffusion across the network.

Two flows spread validated intelligence outward so a lesson learned by one
region benefits its neighbours:

  • practice diffusion — a practice that is validated in a cell (enough adopters,
    high success rate) becomes a KnowledgeItem and is diffused to adjacent cells
    growing the same crop as a suggestion;
  • alert diffusion    — a detected outbreak's predicted at-risk cells receive a
    pre-emptive alert KnowledgeItem before the disease arrives.

The region graph is proximity (grid adjacency); ``knowledge_for(cell)`` returns
everything the network has diffused into a region — the collective memory a new
farmer inherits on day one.
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Optional

from network.contributions import SignalType
from network.privacy import K_ANON, cell_neighbors
from network.repository import KnowledgeItem, NetworkRepo

VALIDATE_MIN_ADOPTERS = K_ANON
VALIDATE_MIN_SUCCESS = 0.6


class KnowledgeDiffusion:
    def __init__(self, repo: NetworkRepo, *, k: int = K_ANON) -> None:
        self.repo = repo
        self.k = k

    # ── practice diffusion ────────────────────────────────────────────────
    def diffuse_practices(self, *, crop: Optional[str] = None,
                          window_days: float = 90.0) -> list[KnowledgeItem]:
        since = time.time() - window_days * 86400
        by_key: dict[tuple, dict] = defaultdict(lambda: {"worked": set(), "tried": set()})
        for c in self.repo.contributions(signal_type=SignalType.PRACTICE, since=since):
            if crop and c.crop != crop:
                continue
            name = c.payload.get("practice")
            if not name:
                continue
            key = (c.cell, c.crop, name)
            by_key[key]["tried"].add(c.token)
            if c.payload.get("worked"):
                by_key[key]["worked"].add(c.token)
        items: list[KnowledgeItem] = []
        for (cell, cr, name), s in by_key.items():
            tried, worked = len(s["tried"]), len(s["worked"])
            if tried >= VALIDATE_MIN_ADOPTERS and worked / tried >= VALIDATE_MIN_SUCCESS:
                targets = cell_neighbors(cell)
                item = KnowledgeItem(
                    topic=f"practice:{name}", origin_cell=cell, crop=cr,
                    content={"practice": name, "success_rate": round(worked / tried, 3),
                             "adopters": tried},
                    evidence_n=tried, validated=True, diffused_to=targets)
                self.repo.add_knowledge(item)
                items.append(item)
        return items

    # ── alert diffusion ───────────────────────────────────────────────────
    def diffuse_alert(self, outbreak, predictions) -> KnowledgeItem:
        targets = [p.to_cell for p in predictions]
        item = KnowledgeItem(
            topic=f"alert:{outbreak.disease}", origin_cell=outbreak.cell,
            crop=outbreak.crop,
            content={"disease": outbreak.disease, "severity": outbreak.severity,
                     "confidence": outbreak.confidence,
                     "predicted": [{"cell": p.to_cell, "risk": p.risk,
                                    "eta_days": p.eta_days} for p in predictions]},
            evidence_n=outbreak.n_reports, validated=True, diffused_to=targets)
        self.repo.add_knowledge(item)
        return item

    # ── what a region inherits ────────────────────────────────────────────
    def knowledge_for(self, cell: str) -> list[dict[str, Any]]:
        out = []
        for k in self.repo.knowledge():
            if cell in k.diffused_to or k.origin_cell == cell:
                out.append({"topic": k.topic, "origin": k.origin_cell,
                            "crop": k.crop, "content": k.content,
                            "validated": k.validated})
        return out
