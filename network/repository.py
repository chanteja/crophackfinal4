"""
network/repository.py — storage protocol + in-memory backend.

Holds anonymized contributions, detected outbreak events, and diffusible
knowledge items. The in-memory backend makes the whole network layer testable
with no infrastructure; a Postgres adapter mirrors the surface for production
(contributions persist already-anonymized, so the database never sees identity).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol, runtime_checkable

from network.contributions import Contribution, SignalType


@dataclass
class OutbreakEvent:
    cell: str
    crop: str
    disease: str
    severity: float
    n_reports: int
    rate: float
    baseline: float
    confidence: float
    detected_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: __import__("uuid").uuid4().hex[:12])


@dataclass
class KnowledgeItem:
    topic: str                          # e.g. "practice:early_drainage" / "alert:Blast"
    origin_cell: str
    crop: str
    content: dict[str, Any] = field(default_factory=dict)
    evidence_n: int = 0
    validated: bool = False
    diffused_to: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: __import__("uuid").uuid4().hex[:12])


@runtime_checkable
class NetworkRepo(Protocol):
    def add_contribution(self, c: Contribution) -> None: ...
    def contributions(self, *, cell: Optional[str] = None, crop: Optional[str] = None,
                      signal_type: Optional[SignalType] = None,
                      since: float = 0.0) -> list[Contribution]: ...
    def cells(self) -> list[str]: ...
    def add_outbreak(self, e: OutbreakEvent) -> None: ...
    def outbreaks(self, since: float = 0.0) -> list[OutbreakEvent]: ...
    def add_knowledge(self, k: KnowledgeItem) -> None: ...
    def knowledge(self) -> list[KnowledgeItem]: ...


class InMemoryNetworkRepo:
    def __init__(self) -> None:
        self._contribs: list[Contribution] = []
        self._outbreaks: list[OutbreakEvent] = []
        self._knowledge: list[KnowledgeItem] = []

    def add_contribution(self, c: Contribution) -> None:
        self._contribs.append(c)

    def contributions(self, *, cell=None, crop=None, signal_type=None,
                      since: float = 0.0) -> list[Contribution]:
        return [c for c in self._contribs
                if (cell is None or c.cell == cell)
                and (crop is None or c.crop == crop)
                and (signal_type is None or c.signal_type == signal_type)
                and c.ts >= since]

    def cells(self) -> list[str]:
        return sorted({c.cell for c in self._contribs})

    def add_outbreak(self, e: OutbreakEvent) -> None:
        self._outbreaks.append(e)

    def outbreaks(self, since: float = 0.0) -> list[OutbreakEvent]:
        return [e for e in self._outbreaks if e.detected_at >= since]

    def add_knowledge(self, k: KnowledgeItem) -> None:
        self._knowledge.append(k)

    def knowledge(self) -> list[KnowledgeItem]:
        return list(self._knowledge)

    def distinct_contributors(self, **kw) -> int:
        return len({c.token for c in self.contributions(**kw)})
