"""
agents/core/contracts.py — the shared vocabulary every agent speaks.

No agent passes raw dicts to another; they exchange typed ``Claim`` and
``AgentProposal`` objects over the bus (mirrors the intelligence-layer discipline
of typed state everywhere). A ``Claim`` is one assertion an agent is willing to
defend — on a ``topic`` (e.g. "irrigation", "rain_forecast", "sell_timing"), with
a ``stance`` (an action key, a scalar, or a label), a confidence, and a rationale.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


@dataclass
class AgentContext:
    """The shared situation snapshot all agents reason over (read-only)."""
    farm_id: str
    crop: str = "Rice"
    soil_type: str = "Loamy"
    irrigation_method: str = "Flood"
    land_acres: float = 1.0
    district: str = "Other"
    days_since_planting: int = 45
    lat: float = 20.59
    lng: float = 78.96
    growth_stage: str = "mid"
    signals: dict[str, Any] = field(default_factory=dict)   # soil_moisture, rain_prob, ...
    budget_inr: Optional[float] = None
    ts: float = field(default_factory=time.time)

    def sig(self, name: str, default: float | None = None) -> Any:
        return self.signals.get(name, default)


@dataclass
class Claim:
    topic: str                      # decision/assertion topic
    stance: Any                     # action key | scalar | label
    confidence: float               # [0,1]
    rationale: str = ""
    utility: Optional[float] = None # optional scalar preference for the stance
    veto: list = field(default_factory=list)  # stances this agent asserts INFEASIBLE
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentProposal:
    agent: str
    domain: str
    claims: list[Claim] = field(default_factory=list)
    primary_action: Optional[str] = None       # action-proposing agents only
    confidence: float = 0.0
    health: float = 1.0
    explanation: dict[str, Any] = field(default_factory=dict)
    objections: list[dict[str, Any]] = field(default_factory=list)  # filled in negotiation
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def claim_on(self, topic: str) -> Optional[Claim]:
        return next((c for c in self.claims if c.topic == topic), None)


class MessageKind(str, Enum):
    PROPOSE = "propose"
    CRITIQUE = "critique"
    INFORM = "inform"
    REQUEST = "request"
    RESPONSE = "response"


@dataclass
class AgentMessage:
    sender: str
    kind: MessageKind
    topic: str
    payload: dict[str, Any] = field(default_factory=dict)
    to: Optional[str] = None                    # None = broadcast
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
