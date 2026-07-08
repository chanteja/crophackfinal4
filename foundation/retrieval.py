"""
foundation/retrieval.py — nearest-neighbour retrieval in embedding space.

Because every farm situation maps to the SAME shared embedding, retrieval is
cross-domain by construction: "find farms whose whole situation resembles this
one" and read what happened to them. Used for retrieval-augmented prediction
(blend the model with realised outcomes of similar farms) and for explanation
("this resembles 9 past cases; 7 recovered after irrigating").

Exact cosine over stored embeddings here; the identical interface backs a
pgvector/FAISS index at scale.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Optional


def _cosine(a, b) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


@dataclass
class EmbeddingIndex:
    items: list[dict[str, Any]] = field(default_factory=list)

    def add(self, key: str, embedding: list[float], *, meta: Optional[dict] = None,
            outcome: Optional[dict] = None) -> None:
        self.items.append({"key": key, "z": list(embedding),
                           "meta": meta or {}, "outcome": outcome})

    def set_outcome(self, key: str, outcome: dict) -> None:
        for it in self.items:
            if it["key"] == key:
                it["outcome"] = outcome

    def query(self, embedding: list[float], k: int = 8, *,
              where: Optional[dict] = None,
              resolved_only: bool = False) -> list[dict[str, Any]]:
        rows = []
        for it in self.items:
            if resolved_only and not it.get("outcome"):
                continue
            if where and any(it["meta"].get(kk) != vv for kk, vv in where.items()):
                continue
            rows.append({**it, "similarity": round(_cosine(embedding, it["z"]), 4)})
        rows.sort(key=lambda r: r["similarity"], reverse=True)
        return rows[:k]

    def outcome_prior(self, embedding: list[float], key: str, k: int = 8) -> Optional[float]:
        """Similarity-weighted mean of a numeric outcome field over neighbours."""
        neigh = self.query(embedding, k=k, resolved_only=True)
        num, den = 0.0, 0.0
        for r in neigh:
            val = (r.get("outcome") or {}).get(key)
            if val is not None:
                num += r["similarity"] * float(val)
                den += r["similarity"]
        return round(num / den, 4) if den else None

    def __len__(self) -> int:
        return len(self.items)
