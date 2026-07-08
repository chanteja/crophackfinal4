"""
agrilearn/memory/decision_memory.py — the proprietary decision memory.

Every recommendation is remembered as (embedding, context, action). When the
outcome arrives it is written back as a reward. At serving time the recommender
asks: "what happened the last time we faced a situation like this one?" The
answer — an outcome-weighted prior per action, drawn only from *our own*
farmers' realities — is something no competitor can reproduce without the same
outcome history. This is the core of the moat.

k-NN is exact cosine over the emphasis-weighted embedding. At the scale where
brute force stops being fine (~10^6 rows) the identical interface is backed by
pgvector / FAISS; the retrieval contract does not change.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Optional

from agrilearn.repositories.base import MemoryRecord, PlatformRepo, cosine


@dataclass
class NeighborPrior:
    """Outcome-weighted evidence aggregated from similar past decisions."""
    action_stats: dict[str, dict[str, float]] = field(default_factory=dict)
    n_neighbors: int = 0
    mean_similarity: float = 0.0

    def best_action(self) -> Optional[str]:
        rated = {a: s for a, s in self.action_stats.items() if s["n"] > 0}
        if not rated:
            return None
        return max(rated, key=lambda a: rated[a]["mean_reward"])

    def reward_for(self, action_key: str) -> Optional[float]:
        s = self.action_stats.get(action_key)
        return s["mean_reward"] if s and s["n"] > 0 else None


class DecisionMemory:
    def __init__(self, repo: PlatformRepo) -> None:
        self.repo = repo

    def remember(self, decision_id: str, embedding: list[float],
                 context: dict[str, Any], action_key: Optional[str]) -> None:
        self.repo.add_memory(MemoryRecord(
            decision_id=decision_id, embedding=embedding,
            context=context, action_key=action_key))

    def record_outcome(self, decision_id: str, reward: float,
                       outcome: dict[str, Any]) -> None:
        self.repo.update_memory_reward(decision_id, reward, outcome)

    def recall(self, query: list[float], k: int = 12, *,
               min_similarity: float = 0.5,
               where: Optional[dict[str, Any]] = None,
               resolved_only: bool = True) -> list[tuple[MemoryRecord, float]]:
        rows = self.repo.all_memories()
        scored: list[tuple[MemoryRecord, float]] = []
        for r in rows:
            if resolved_only and r.reward is None:
                continue
            if where and any(r.context.get(kk) != vv for kk, vv in where.items()):
                continue
            sim = cosine(query, r.embedding)
            if sim >= min_similarity:
                scored.append((r, sim))
        scored.sort(key=lambda t: t[1], reverse=True)
        return scored[:k]

    def neighbor_prior(self, query: list[float], k: int = 12, *,
                       where: Optional[dict[str, Any]] = None) -> NeighborPrior:
        """Similarity-weighted reward per action from the k nearest resolved
        decisions. This is a *data-driven prior* the recommender blends in."""
        neigh = self.recall(query, k=k, where=where, resolved_only=True)
        agg: dict[str, list[tuple[float, float]]] = defaultdict(list)  # action → (reward, sim)
        for rec, sim in neigh:
            if rec.action_key is not None and rec.reward is not None:
                agg[rec.action_key].append((rec.reward, sim))
        stats: dict[str, dict[str, float]] = {}
        for action, pairs in agg.items():
            wsum = sum(s for _, s in pairs) or 1.0
            mean_reward = sum(r * s for r, s in pairs) / wsum
            stats[action] = {"mean_reward": round(mean_reward, 4),
                             "n": len(pairs),
                             "weight": round(wsum, 4)}
        mean_sim = sum(s for _, s in neigh) / len(neigh) if neigh else 0.0
        return NeighborPrior(action_stats=stats, n_neighbors=len(neigh),
                             mean_similarity=round(mean_sim, 4))
