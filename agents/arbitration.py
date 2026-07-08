"""
agents/arbitration.py — the Arbitration Engine.

When agents conflict, arbitration decides — not by majority vote (experts are not
equal on every topic) but by *authority-weighted, health-discounted confidence*:

    weight(agent, stance) = authority(agent, topic) · claim_confidence · agent_health

Weights for the same stance sum; the highest-weight stance wins. So on irrigation
the Water Agent's domain authority dominates by default, but a high-confidence
Weather veto (heavy rain) or Finance veto (over budget) can still outweigh it —
exactly the desired behaviour. Every score is returned for explainability.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agents.conflict import Conflict
from agents.core.base import BaseAgent
from agents.core.contracts import AgentProposal


@dataclass
class Resolution:
    topic: str
    winner_stance: Any
    scores: dict[str, float] = field(default_factory=dict)     # stance → total weight
    contributions: list[dict[str, Any]] = field(default_factory=list)
    rationale: str = ""


class ArbitrationEngine:
    def __init__(self, agents_by_name: dict[str, BaseAgent]) -> None:
        self.agents = agents_by_name

    def resolve(self, conflict: Conflict,
                proposals: list[AgentProposal]) -> Resolution:
        health = {p.agent: p.health for p in proposals}
        forbidden = set(conflict.vetoes or [])
        scores: dict[str, float] = {}
        contributions: list[dict[str, Any]] = []
        for party in conflict.parties:
            if party["stance"] in forbidden:
                continue  # hard feasibility veto removes this stance from contention
            agent = self.agents.get(party["agent"])
            authority = agent.authority_on(conflict.topic) if agent else 0.0
            w = round(authority * party["confidence"] * health.get(party["agent"], 1.0), 4)
            scores[party["stance"]] = round(scores.get(party["stance"], 0.0) + w, 4)
            contributions.append({"agent": party["agent"], "stance": party["stance"],
                                  "authority": authority, "confidence": party["confidence"],
                                  "health": round(health.get(party["agent"], 1.0), 3),
                                  "weight": w})
        winner = max(scores, key=lambda s: scores[s]) if scores else None
        veto_note = (f" (vetoed/infeasible: {sorted(forbidden)})" if forbidden else "")
        return Resolution(
            topic=conflict.topic, winner_stance=winner, scores=scores,
            contributions=sorted(contributions, key=lambda c: c["weight"], reverse=True),
            rationale=f"'{winner}' wins on {conflict.topic}: "
                      f"authority×confidence×health = {scores.get(winner, 0):.3f}" + veto_note)

    def resolve_all(self, conflicts: list[Conflict],
                    proposals: list[AgentProposal]) -> list[Resolution]:
        return [self.resolve(c, proposals) for c in conflicts]
