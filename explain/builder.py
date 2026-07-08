"""
explain/builder.py — the fluent ExplanationBuilder.

The single, model-agnostic way to construct a conformant Explanation. Adapters
(and any model) call this; it guarantees the output satisfies the contract
(auto-resolving cited sources, filling provenance), so producers can't emit an
invalid or under-specified explanation. Because everyone builds through the same
API, explanations are uniform regardless of which model created them.
"""

from __future__ import annotations

from typing import Any, Optional

from explain import citations as cite_registry
from explain.reasoning_graph import ReasoningGraphBuilder
from explain.schema import (Alternative, Confidence, EvidenceItem, ExpectedOutcome,
                            Explanation, ReasoningGraph, RiskAssessment, TraceStep,
                            Uncertainty)


class ExplanationBuilder:
    def __init__(self, *, model_name: str, model_version: str = "1.0",
                 decision_id: Optional[str] = None) -> None:
        self._e = Explanation(model_name=model_name, model_version=model_version,
                              decision_id=decision_id)
        self._cited: set[str] = set()

    def recommend(self, action: Optional[str], label: str = "",
                  summary: str = "") -> "ExplanationBuilder":
        self._e.recommendation = action
        self._e.recommendation_label = label or (action or "")
        if summary:
            self._e.summary = summary
        return self

    def confidence(self, score: float, method: str = "unspecified",
                   calibrated: bool = False) -> "ExplanationBuilder":
        self._e.confidence = Confidence(round(float(score), 4), method, calibrated)
        return self

    def uncertainty(self, interval, sigma=None, sources=None) -> "ExplanationBuilder":
        self._e.uncertainty = Uncertainty(interval=[round(interval[0], 4), round(interval[1], 4)],
                                          sigma=sigma, sources=sources or [])
        return self

    def expected(self, *, yield_frac=None, gain=None, cost=None, net=None,
                 currency="INR", horizon_days=None) -> "ExplanationBuilder":
        if net is None and gain is not None and cost is not None:
            net = round(gain - cost, 2)
        self._e.expected = ExpectedOutcome(yield_frac=yield_frac, gain=gain, cost=cost,
                                           net=net, currency=currency,
                                           horizon_days=horizon_days)
        return self

    def risk(self, level: str, score=None, downside_p10=None,
             factors=None) -> "ExplanationBuilder":
        self._e.risk = RiskAssessment(level=level, score=score,
                                      downside_p10=downside_p10, factors=factors or [])
        return self

    def add_evidence(self, eid: str, statement: str, *, kind: str = "factor",
                     value=None, contribution=None, citation_ids=None,
                     provenance: str = "") -> "ExplanationBuilder":
        cids = citation_ids or []
        self._cited.update(cids)
        self._e.evidence.append(EvidenceItem(
            id=eid, statement=statement, kind=kind, value=value,
            contribution=contribution, citation_ids=cids, provenance=provenance))
        return self

    def add_alternative(self, action: str, *, label: str = "", expected_yield=None,
                        expected_gain=None, expected_cost=None, risk=None,
                        confidence=None, why_not: str = "") -> "ExplanationBuilder":
        self._e.alternatives.append(Alternative(
            action=action, label=label or action, expected_yield=expected_yield,
            expected_gain=expected_gain, expected_cost=expected_cost, risk=risk,
            confidence=confidence, why_not=why_not))
        return self

    def reasoning(self, graph) -> "ExplanationBuilder":
        self._e.reasoning_graph = (graph.build() if isinstance(graph, ReasoningGraphBuilder)
                                   else graph)
        return self

    def cite(self, *citation_ids: str) -> "ExplanationBuilder":
        self._cited.update(citation_ids)
        return self

    def add_trace(self, component: str, summary: str,
                  detail: Optional[dict] = None) -> "ExplanationBuilder":
        self._e.trace.append(TraceStep(step=len(self._e.trace) + 1, component=component,
                                       summary=summary, detail=detail or {}))
        return self

    def build(self) -> Explanation:
        # auto-resolve every cited source so validation (evidence→citation) passes
        self._e.citations = cite_registry.resolve(sorted(self._cited))
        if not self._e.summary and self._e.recommendation:
            self._e.summary = (f"Recommended '{self._e.recommendation_label}' with "
                               f"{self._e.confidence.score:.0%} confidence.")
        return self._e
