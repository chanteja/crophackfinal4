"""
causal/graph.py — the Cause Graph (a causal DAG).

Encodes the *qualitative* causal structure: which variable is a direct cause of
which. On top of the structure it answers the graph-theoretic questions causal
inference needs: ancestors/descendants, directed paths (causal chains), backdoor
paths (confounding routes), and d-separation (are X and Y independent given Z?).
These drive identifiability — whether a causal effect can be estimated, and what
must be adjusted for.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional


@dataclass
class CauseGraph:
    #: child → list of parents (direct causes)
    parents: dict[str, list[str]] = field(default_factory=dict)

    def add(self, node: str, causes: Iterable[str] = ()) -> None:
        self.parents.setdefault(node, [])
        for c in causes:
            self.parents.setdefault(c, [])
            if c not in self.parents[node]:
                self.parents[node].append(c)

    # ── basic structure ──────────────────────────────────────────────────
    @property
    def nodes(self) -> list[str]:
        return list(self.parents.keys())

    def children(self, node: str) -> list[str]:
        return [n for n, ps in self.parents.items() if node in ps]

    def roots(self) -> list[str]:
        return [n for n, ps in self.parents.items() if not ps]

    def edges(self) -> list[tuple[str, str]]:
        return [(p, c) for c, ps in self.parents.items() for p in ps]

    def topo_order(self) -> list[str]:
        order, seen = [], set()

        def visit(n: str, stack: set):
            if n in seen:
                return
            if n in stack:
                raise ValueError(f"cycle at {n}")
            stack.add(n)
            for p in self.parents.get(n, []):
                visit(p, stack)
            stack.discard(n)
            seen.add(n)
            order.append(n)

        for n in self.parents:
            visit(n, set())
        return order

    # ── ancestry ─────────────────────────────────────────────────────────
    def ancestors(self, node: str) -> set[str]:
        out, stack = set(), list(self.parents.get(node, []))
        while stack:
            p = stack.pop()
            if p not in out:
                out.add(p)
                stack.extend(self.parents.get(p, []))
        return out

    def descendants(self, node: str) -> set[str]:
        out, stack = set(), list(self.children(node))
        while stack:
            c = stack.pop()
            if c not in out:
                out.add(c)
                stack.extend(self.children(c))
        return out

    # ── paths ────────────────────────────────────────────────────────────
    def directed_paths(self, src: str, dst: str) -> list[list[str]]:
        """All directed causal chains src → … → dst."""
        paths: list[list[str]] = []

        def dfs(node: str, path: list[str]):
            if node == dst:
                paths.append(path[:])
                return
            for c in self.children(node):
                if c not in path:
                    dfs(c, path + [c])

        dfs(src, [src])
        return paths

    def _undirected_adj(self) -> dict[str, set[str]]:
        adj: dict[str, set[str]] = {n: set() for n in self.parents}
        for c, ps in self.parents.items():
            for p in ps:
                adj[c].add(p)
                adj[p].add(c)
        return adj

    def backdoor_paths(self, src: str, dst: str) -> list[list[str]]:
        """Undirected paths from src to dst that start with an arrow INTO src
        (i.e. src ← …). These are the confounding routes to be blocked."""
        adj = self._undirected_adj()
        results: list[list[str]] = []

        def dfs(node: str, path: list[str]):
            for nb in adj[node]:
                if nb in path:
                    continue
                if nb == dst:
                    if len(path) >= 1 and path[0] in self.parents.get(src, []):
                        # first hop was a parent of src → back-door
                        results.append(path + [nb])
                    elif path and path[0] in self.parents.get(src, []):
                        results.append(path + [nb])
                    continue
                dfs(nb, path + [nb])

        for first in self.parents.get(src, []):        # start with src ← first
            dfs(first, [first])
        # dedupe
        uniq = []
        for p in results:
            full = [src] + p
            if full not in uniq:
                uniq.append(full)
        return uniq

    # ── d-separation (are X ⟂ Y | Z?) ────────────────────────────────────
    def d_separated(self, x: str, y: str, given: Optional[set[str]] = None) -> bool:
        z = set(given or ())
        # reachable set from x via active paths (Bayes-ball, simplified)
        adj_children = {n: set(self.children(n)) for n in self.parents}
        adj_parents = {n: set(self.parents.get(n, [])) for n in self.parents}
        visited = set()
        # (node, direction): direction True = arriving via parent (→), False = via child (←)
        frontier = [(x, True), (x, False)]
        reach = set()
        while frontier:
            node, from_parent = frontier.pop()
            if (node, from_parent) in visited:
                continue
            visited.add((node, from_parent))
            reach.add(node)
            if not from_parent:              # arrived via child edge (node ← child)
                if node not in z:
                    for p in adj_parents[node]:
                        frontier.append((p, False))
                    for c in adj_children[node]:
                        frontier.append((c, True))
            else:                            # arrived via parent edge (node → )
                if node not in z:
                    for c in adj_children[node]:
                        frontier.append((c, True))
                # collider: node is a collision if approached via parent; open if in z or has descendant in z
                if node in z or (self.descendants(node) & z):
                    for p in adj_parents[node]:
                        frontier.append((p, False))
        return y not in (reach - {x})
