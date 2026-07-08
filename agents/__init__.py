"""
agents/ — CropDoctor Multi-Agent Reasoning (V24).

Replaces the single centralised reasoning engine with a society of nine
independent, specialised agents that collaborate to produce the recommendation:

    Disease · Weather · Water · Market · Finance · Risk ·
    Government-Scheme · Knowledge · Planning

Each agent owns its own memory, reasoning, tools, confidence, health and
explanation. The old monolithic optimiser survives only as the *Water Agent* —
one voice among nine — and no longer has the final word. The recommendation
emerges from a collaboration protocol:

    reason → negotiate → detect conflicts → arbitrate → reach consensus

wired through an Agent Registry, an Agent Bus, a Negotiation Layer, an
Arbitration Engine, Conflict Resolution, and a Consensus Engine.

Pure logic over injected stores (the project convention): the whole society is
unit-testable with zero infrastructure and reuses the intelligence/, agrilearn/,
and twin/ engines as agent tools rather than re-deriving them.
"""

__version__ = "24.0.0"
