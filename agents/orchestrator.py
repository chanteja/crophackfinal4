"""
agents/orchestrator.py — the collaboration protocol.

Runs the full society end-to-end and returns a recommendation that no single
component authored:

    1. REASON     every registered agent independently forms a proposal
    2. NEGOTIATE  agents critique/revise on peer evidence (bus-mediated)
    3. CONFLICT   incompatible decision claims are detected
    4. ARBITRATE  conflicts resolved by authority × confidence × health
    5. CONSENSUS  surviving claims assembled into the final plan + confidence

The orchestrator is thin on purpose — all intelligence lives in the agents and
the four collaboration layers, so adding an agent or changing a policy needs no
orchestrator change.
"""

from __future__ import annotations

from typing import Any

from agents.arbitration import ArbitrationEngine
from agents.conflict import detect as detect_conflicts
from agents.consensus import ConsensusEngine, FinalRecommendation
from agents.core.contracts import AgentMessage, MessageKind
from agents.negotiation import NegotiationLayer
from agents.registry import AgentRegistry


class MultiAgentOrchestrator:
    def __init__(self, registry: AgentRegistry, *, bus=None,
                 negotiation: NegotiationLayer | None = None,
                 consensus: ConsensusEngine | None = None) -> None:
        self.registry = registry
        self.bus = bus
        self.negotiation = negotiation or NegotiationLayer(bus=bus, rounds=1)
        self.consensus = consensus or ConsensusEngine()

    def run(self, ctx) -> FinalRecommendation:
        agents = self.registry.all()

        # 1. independent reasoning
        pairs = [(a, a.reason(ctx)) for a in agents]
        if self.bus is not None:
            for a, p in pairs:
                self.bus.publish(AgentMessage(sender=a.name, kind=MessageKind.PROPOSE,
                                              topic="proposal",
                                              payload={"confidence": p.confidence,
                                                       "action": p.primary_action}))

        # 2. negotiation
        proposals, neg_log = self.negotiation.run(pairs, ctx)

        # 3. conflict detection
        conflicts = detect_conflicts(proposals)

        # 4. arbitration
        arbiter = ArbitrationEngine({a.name: a for a in agents})
        resolutions = arbiter.resolve_all(conflicts, proposals)

        # 5. consensus
        return self.consensus.build(proposals, resolutions, ctx,
                                    negotiation_log=neg_log)
