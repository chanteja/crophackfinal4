"""
agrilearn/knowledge_graph/graph.py — learnable agricultural knowledge graph.

Edge weight fuses a seed prior with learned evidence:

    weight = (prior·k + successes) / (k + n_observations)          (Beta-mean)

so a seed edge starts at its textbook value and moves toward the empirical
success rate as observations accumulate — with confidence n_observations that
lets consumers discount thin edges. ``observe_cooccurrence`` additionally tracks
PMI between diseases/regions so the graph *discovers* associations no one seeded
(e.g. a new disease that keeps appearing after a specific weather regime).

This is a proprietary asset: its edges are a compressed, queryable summary of
every outcome the platform has ever seen. A competitor starting today has an
empty graph.
"""

from __future__ import annotations

import math
from typing import Optional

from agrilearn.knowledge_graph.schema import Rel, SEED_EDGES
from agrilearn.repositories.base import KGEdge, PlatformRepo

_PRIOR_STRENGTH = 4.0     # k: how many observations a seed prior is "worth"


class KnowledgeGraph:
    def __init__(self, repo: PlatformRepo) -> None:
        self.repo = repo

    # ── seeding ───────────────────────────────────────────────────────────
    def seed(self) -> int:
        n = 0
        for s, rel, t, w in SEED_EDGES:
            r = rel.value if isinstance(rel, Rel) else rel
            if self.repo.get_edge(s, r, t) is None:
                self.repo.upsert_edge(KGEdge(
                    source=s, relation=r, target=t, weight=w, n_observations=0,
                    context={"seed_prior": w, "successes": 0.0, "trials": 0}))
                n += 1
        return n

    # ── learning ──────────────────────────────────────────────────────────
    def observe(self, source: str, relation, target: str, *,
                success: float, weight_context: Optional[dict] = None) -> KGEdge:
        """Record one trial of (source -relation-> target). ``success`` ∈ [0,1]."""
        r = relation.value if isinstance(relation, Rel) else relation
        edge = self.repo.get_edge(source, r, target)
        if edge is None:
            edge = KGEdge(source=source, relation=r, target=target, weight=0.0,
                          context={"seed_prior": 0.0, "successes": 0.0, "trials": 0})
        prior = float(edge.context.get("seed_prior", 0.0))
        successes = float(edge.context.get("successes", 0.0)) + float(success)
        trials = int(edge.context.get("trials", 0)) + 1
        edge.context.update({"successes": successes, "trials": trials})
        if weight_context:
            edge.context.update(weight_context)
        edge.n_observations = trials
        edge.weight = round((prior * _PRIOR_STRENGTH + successes) /
                            (_PRIOR_STRENGTH + trials), 4)
        self.repo.upsert_edge(edge)
        return edge

    def observe_cooccurrence(self, a: str, b: str, *, joint: int, na: int,
                             nb: int, total: int) -> KGEdge:
        """Symmetric CO_OCCURS edge weighted by normalised PMI ∈ roughly [0,1]."""
        p_ab = joint / max(total, 1)
        p_a = na / max(total, 1)
        p_b = nb / max(total, 1)
        pmi = math.log(max(p_ab, 1e-9) / max(p_a * p_b, 1e-9))
        npmi = pmi / max(-math.log(max(p_ab, 1e-9)), 1e-9)   # ∈ [-1, 1]
        w = round(max(0.0, npmi), 4)
        src, tgt = sorted([a, b])
        edge = KGEdge(source=src, relation=Rel.CO_OCCURS.value, target=tgt,
                      weight=w, n_observations=joint,
                      context={"pmi": round(pmi, 4), "npmi": round(npmi, 4),
                               "joint": joint})
        self.repo.upsert_edge(edge)
        return edge

    # ── queries ───────────────────────────────────────────────────────────
    def susceptible_diseases(self, crop_name: str,
                             min_conf: int = 0) -> list[tuple[str, float, int]]:
        from agrilearn.knowledge_graph.schema import crop
        rows = self.repo.edges_from(crop(crop_name), Rel.SUSCEPTIBLE_TO.value)
        rows = [e for e in rows if e.n_observations >= min_conf]
        rows.sort(key=lambda e: e.weight, reverse=True)
        return [(e.target.split(":", 1)[1], e.weight, e.n_observations) for e in rows]

    def action_affinity(self, action_name: str) -> list[tuple[str, float, int]]:
        from agrilearn.knowledge_graph.schema import action
        rows = self.repo.edges_from(action(action_name), Rel.EFFECTIVE_FOR.value)
        rows.sort(key=lambda e: e.weight, reverse=True)
        return [(e.target, e.weight, e.n_observations) for e in rows]

    def neighbors(self, node: str, relation=None) -> list[KGEdge]:
        r = relation.value if isinstance(relation, Rel) else relation
        return self.repo.edges_from(node, r)

    def stats(self) -> dict:
        edges = self.repo.all_edges()
        return {"n_edges": len(edges),
                "n_learned": sum(1 for e in edges if e.n_observations > 0),
                "relations": sorted({e.relation for e in edges})}
