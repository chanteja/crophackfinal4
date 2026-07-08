"""
explain/schema.py — the stable, versioned Explanation contract.

This is the interface every model explains INTO. It is intentionally free of any
model-specific type: only plain, serialisable fields. That decoupling is what
lets an explanation survive model replacement — consumers depend on this schema,
never on how a particular model computed it. ``schema_version`` and ``model``
provenance are embedded in every record so it is self-describing forever.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Optional

SCHEMA_VERSION = "1.0"


@dataclass
class Confidence:
    score: float                          # 0..1
    method: str = "unspecified"           # how it was computed
    calibrated: bool = False


@dataclass
class Uncertainty:
    interval: list[float] = field(default_factory=lambda: [0.0, 0.0])  # [lo, hi] on outcome
    sigma: Optional[float] = None
    kind: str = "aleatoric+epistemic"
    sources: list[str] = field(default_factory=list)


@dataclass
class EvidenceItem:
    id: str
    statement: str                        # human-readable evidentiary claim
    kind: str = "factor"                  # factor | observation | model | peer | regional
    value: Optional[float] = None
    contribution: Optional[float] = None  # signed effect on the decision/outcome
    citation_ids: list[str] = field(default_factory=list)
    provenance: str = ""


@dataclass
class ReasoningNode:
    id: str
    label: str
    kind: str                             # input | factor | intermediate | action | outcome
    value: Optional[Any] = None


@dataclass
class ReasoningEdge:
    source: str
    target: str
    relation: str = "influences"          # influences | causes | supports | contradicts
    weight: Optional[float] = None


@dataclass
class ReasoningGraph:
    nodes: list[ReasoningNode] = field(default_factory=list)
    edges: list[ReasoningEdge] = field(default_factory=list)


@dataclass
class ExpectedOutcome:
    yield_frac: Optional[float] = None
    gain: Optional[float] = None          # expected benefit (currency)
    cost: Optional[float] = None          # expected cost (currency)
    net: Optional[float] = None
    currency: str = "INR"
    horizon_days: Optional[int] = None


@dataclass
class RiskAssessment:
    level: str = "unknown"                # low | moderate | high
    score: Optional[float] = None         # 0..1
    downside_p10: Optional[float] = None  # worst-case yield/outcome
    factors: list[str] = field(default_factory=list)


@dataclass
class Alternative:
    action: str
    label: str = ""
    expected_yield: Optional[float] = None
    expected_gain: Optional[float] = None
    expected_cost: Optional[float] = None
    risk: Optional[str] = None
    confidence: Optional[float] = None
    why_not: str = ""


@dataclass
class Citation:
    id: str
    title: str
    source: str = ""
    kind: str = "reference"               # reference | dataset | model | regulation
    url: Optional[str] = None


@dataclass
class TraceStep:
    step: int
    component: str
    summary: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class Explanation:
    # ── provenance (self-describing) ─────────────────────────────────────
    schema_version: str = SCHEMA_VERSION
    explanation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    decision_id: Optional[str] = None
    model_name: str = "unknown"
    model_version: str = "unknown"
    created_at: float = field(default_factory=time.time)

    # ── the recommendation ───────────────────────────────────────────────
    recommendation: Optional[str] = None
    recommendation_label: str = ""
    summary: str = ""

    # ── required explanatory content ─────────────────────────────────────
    confidence: Confidence = field(default_factory=lambda: Confidence(0.0))
    uncertainty: Uncertainty = field(default_factory=Uncertainty)
    expected: ExpectedOutcome = field(default_factory=ExpectedOutcome)
    risk: RiskAssessment = field(default_factory=RiskAssessment)
    evidence: list[EvidenceItem] = field(default_factory=list)
    reasoning_graph: ReasoningGraph = field(default_factory=ReasoningGraph)
    alternatives: list[Alternative] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    trace: list[TraceStep] = field(default_factory=list)

    # ── serialisation (self-contained) ───────────────────────────────────
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Explanation":
        d = dict(d)
        conf = d.pop("confidence", {}) or {}
        unc = d.pop("uncertainty", {}) or {}
        exp = d.pop("expected", {}) or {}
        risk = d.pop("risk", {}) or {}
        rg = d.pop("reasoning_graph", {}) or {}
        ev = d.pop("evidence", []) or []
        alt = d.pop("alternatives", []) or []
        cit = d.pop("citations", []) or []
        tr = d.pop("trace", []) or []
        known = {f for f in cls.__dataclass_fields__}
        base = {k: v for k, v in d.items() if k in known}
        e = cls(**base)
        e.confidence = Confidence(**conf) if conf else Confidence(0.0)
        e.uncertainty = Uncertainty(**unc) if unc else Uncertainty()
        e.expected = ExpectedOutcome(**exp) if exp else ExpectedOutcome()
        e.risk = RiskAssessment(**risk) if risk else RiskAssessment()
        e.reasoning_graph = ReasoningGraph(
            nodes=[ReasoningNode(**n) for n in rg.get("nodes", [])],
            edges=[ReasoningEdge(**x) for x in rg.get("edges", [])])
        e.evidence = [EvidenceItem(**x) for x in ev]
        e.alternatives = [Alternative(**x) for x in alt]
        e.citations = [Citation(**x) for x in cit]
        e.trace = [TraceStep(**x) for x in tr]
        return e
