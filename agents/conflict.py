"""
agents/conflict.py — Conflict Resolution (detection).

A conflict exists when two or more agents make *incompatible* claims on the same
decision topic — e.g. Water says ``irrigate_today`` while Finance says
``irrigate_half`` and Weather says ``no_irrigation``. We only treat *decision*
topics as conflictable (action/label stances); advisory topics (schemes, tips)
simply accumulate. Detected conflicts are handed to the Arbitration Engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agents.core.contracts import AgentProposal, Claim

DECISION_TOPICS = {"irrigation", "sell_timing", "disease_risk"}


@dataclass
class Conflict:
    topic: str
    parties: list[dict[str, Any]] = field(default_factory=list)  # {agent, stance, confidence}
    stances: list[Any] = field(default_factory=list)
    vetoes: list[Any] = field(default_factory=list)  # stances asserted infeasible


def detect(proposals: list[AgentProposal]) -> list[Conflict]:
    by_topic: dict[str, list[tuple[str, Claim]]] = {}
    for p in proposals:
        for c in p.claims:
            if c.topic in DECISION_TOPICS:
                by_topic.setdefault(c.topic, []).append((p.agent, c))
    conflicts: list[Conflict] = []
    for topic, items in by_topic.items():
        stances = {c.stance for _, c in items}
        vetoes = sorted({v for _, c in items for v in (c.veto or [])}, key=str)
        if len(stances) >= 2 or vetoes:
            conflicts.append(Conflict(
                topic=topic,
                parties=[{"agent": a, "stance": c.stance, "confidence": c.confidence}
                         for a, c in items],
                stances=sorted(stances, key=str), vetoes=vetoes))
    return conflicts
