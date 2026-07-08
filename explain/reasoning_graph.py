"""
explain/reasoning_graph.py — model-agnostic reasoning DAG builder.

Assembles the "why" as an explicit graph: inputs → factors → the chosen action →
the expected outcome, with signed/weighted edges. It is a *presentation* of
reasoning in the stable schema, so any model can populate it and any consumer can
read/draw it identically. Includes a critical-path extraction (the dominant chain
of influence) for concise narratives.
"""

from __future__ import annotations

from typing import Any, Optional

from explain.schema import ReasoningEdge, ReasoningGraph, ReasoningNode


class ReasoningGraphBuilder:
    def __init__(self) -> None:
        self._nodes: dict[str, ReasoningNode] = {}
        self._edges: list[ReasoningEdge] = []

    def node(self, node_id: str, label: str, kind: str,
             value: Any = None) -> "ReasoningGraphBuilder":
        self._nodes[node_id] = ReasoningNode(node_id, label, kind, value)
        return self

    def input(self, node_id, label, value=None):
        return self.node(node_id, label, "input", value)

    def factor(self, node_id, label, value=None):
        return self.node(node_id, label, "factor", value)

    def intermediate(self, node_id, label, value=None):
        return self.node(node_id, label, "intermediate", value)

    def action(self, node_id, label, value=None):
        return self.node(node_id, label, "action", value)

    def outcome(self, node_id, label, value=None):
        return self.node(node_id, label, "outcome", value)

    def link(self, source: str, target: str, relation: str = "influences",
             weight: Optional[float] = None) -> "ReasoningGraphBuilder":
        self._edges.append(ReasoningEdge(source, target, relation, weight))
        return self

    def build(self) -> ReasoningGraph:
        return ReasoningGraph(nodes=list(self._nodes.values()), edges=list(self._edges))

    # ── analysis ──────────────────────────────────────────────────────────
    def critical_path(self, to_node: str) -> list[str]:
        """Highest-|weight| chain of influence terminating at ``to_node``."""
        parents: dict[str, list[tuple[str, float]]] = {}
        for e in self._edges:
            parents.setdefault(e.target, []).append((e.source, abs(e.weight or 0.0)))
        path = [to_node]
        cur = to_node
        seen = {to_node}
        while cur in parents and parents[cur]:
            src, _ = max(parents[cur], key=lambda t: t[1])
            if src in seen:
                break
            path.insert(0, src)
            seen.add(src)
            cur = src
        return path


def graph_to_text(graph: ReasoningGraph) -> str:
    labels = {n.id: n.label for n in graph.nodes}
    lines = []
    for e in graph.edges:
        w = f" ({e.weight:+.2f})" if e.weight is not None else ""
        lines.append(f"{labels.get(e.source, e.source)} —{e.relation}{w}→ "
                     f"{labels.get(e.target, e.target)}")
    return "\n".join(lines)
