"""
agents/negotiation.py — the Negotiation Layer.

Before anything is aggregated, agents see each other's proposals and may critique
or revise. This is where independent experts *update on peer evidence*: the Water
Agent concedes when the Weather Agent forecasts heavy rain; any agent can lodge
an objection that the arbitration/consensus layers take into account. Runs a
fixed number of rounds (default 1) to keep it bounded and deterministic.
"""

from __future__ import annotations

from typing import Any

from agents.core.base import BaseAgent
from agents.core.contracts import AgentMessage, AgentProposal, MessageKind


class NegotiationLayer:
    def __init__(self, bus=None, rounds: int = 1) -> None:
        self.bus = bus
        self.rounds = rounds

    def run(self, pairs: list[tuple[BaseAgent, AgentProposal]],
            ctx) -> tuple[list[AgentProposal], list[dict[str, Any]]]:
        proposals = [p for _, p in pairs]
        log: list[dict[str, Any]] = []
        for _ in range(self.rounds):
            for agent, own in pairs:
                peers = [p for p in proposals if p is not own]
                objections = agent.review(own, peers, ctx)
                for o in objections:
                    own.objections.append(o)
                    log.append({"by": agent.name, **o})
                    if self.bus is not None:
                        self.bus.publish(AgentMessage(
                            sender=agent.name, kind=MessageKind.CRITIQUE,
                            topic=o.get("topic", ""), payload=o))
        return proposals, log
