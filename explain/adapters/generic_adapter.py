"""
explain/adapters/generic_adapter.py — universal fallback adapter.

Turns ANY model's output — as long as it exposes an action and a confidence — into
a valid Explanation. This is the guarantee that *every* model, even one we don't
have a bespoke adapter for yet, can still explain itself in the stable contract.
"""

from __future__ import annotations

from typing import Any

from explain.builder import ExplanationBuilder
from explain.schema import Explanation


def from_generic(output: dict[str, Any], *, model_name: str = "unknown",
                 model_version: str = "1.0", decision_id: str | None = None
                 ) -> Explanation:
    b = ExplanationBuilder(model_name=model_name, model_version=model_version,
                           decision_id=decision_id)
    b.recommend(output.get("action") or output.get("recommendation"),
                output.get("label", ""), output.get("summary", ""))
    b.confidence(float(output.get("confidence", 0.0)), output.get("confidence_method", "model"))
    iv = output.get("interval") or [0.0, 0.0]
    b.uncertainty(iv, sigma=output.get("sigma"))
    b.expected(yield_frac=output.get("expected_yield"), gain=output.get("expected_gain"),
               cost=output.get("expected_cost"))
    b.risk(output.get("risk_level", "unknown"), score=output.get("risk_score"))
    for i, ev in enumerate(output.get("evidence", [])):
        if isinstance(ev, str):
            b.add_evidence(f"e{i}", ev)
        else:
            b.add_evidence(f"e{i}", ev.get("statement", str(ev)),
                           contribution=ev.get("contribution"),
                           citation_ids=ev.get("citation_ids", []))
    for alt in output.get("alternatives", []):
        b.add_alternative(alt.get("action", "?"), why_not=alt.get("why_not", ""),
                          expected_yield=alt.get("expected_yield"))
    return b.build()
