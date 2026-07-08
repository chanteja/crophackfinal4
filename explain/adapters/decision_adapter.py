"""explain/adapters/decision_adapter.py — V20 Decision → Explanation."""
from __future__ import annotations

from typing import Any

from explain.builder import ExplanationBuilder
from explain.reasoning_graph import ReasoningGraphBuilder
from explain.schema import Explanation


def _as_dict(decision) -> dict[str, Any]:
    if isinstance(decision, dict):
        return decision
    import dataclasses
    d = {"tier": getattr(decision, "tier", None),
         "confidence": getattr(decision, "confidence", 0.0),
         "utility": getattr(decision, "utility", None),
         "ranking": getattr(decision, "ranking", []),
         "explanation": getattr(decision, "explanation", {}),
         "governance": getattr(decision, "governance", {}),
         "decision_id": getattr(decision, "decision_id", None)}
    a = getattr(decision, "action", None)
    d["action"] = {"key": getattr(a, "key", None), "label": getattr(a, "label", "")} if a else None
    d["engine_health"] = [getattr(e, "engine", "?") for e in getattr(decision, "engine_health", [])]
    return d


def from_decision(decision, *, model_name: str = "v20_decision_engine",
                  model_version: str = "20.0") -> Explanation:
    d = _as_dict(decision)
    action = (d.get("action") or {}).get("key")
    label = (d.get("action") or {}).get("label", "")
    ranking = d.get("ranking", [])
    chosen = next((r for r in ranking if r.get("action") == action), {})
    b = ExplanationBuilder(model_name=model_name, model_version=model_version,
                           decision_id=d.get("decision_id"))
    b.recommend(action, label)
    b.confidence(float(d.get("confidence", 0.0)), "risk_adjusted_utility_margin",
                 calibrated=True)
    b.uncertainty([chosen.get("yield_p10", 0.0), chosen.get("yield_p90", 0.0)],
                  sources=["monte_carlo_simulation"])
    b.expected(yield_frac=chosen.get("yield_mean"),
               gain=chosen.get("profit_index"), cost=chosen.get("water_litres"),
               horizon_days=7)
    dz = chosen.get("disease_risk", 0.0)
    b.risk("high" if dz >= 0.5 else "moderate" if dz >= 0.2 else "low",
           score=dz, downside_p10=chosen.get("yield_p10"),
           factors=[f"disease risk {dz:.2f}"] if dz else [])
    # evidence from exact factor attribution
    factors = (d.get("explanation", {}) or {}).get("factors", {})
    rg = ReasoningGraphBuilder().action("act", label or "action").outcome(
        "out", "Expected yield", chosen.get("yield_mean"))
    items = factors.items() if isinstance(factors, dict) else enumerate(factors)
    for i, (name, val) in enumerate(items):
        contrib = float(val) if isinstance(val, (int, float)) else None
        b.add_evidence(f"f{i}", f"{name}", contribution=contrib,
                       citation_ids=["water_balance", "fao56", "fao33"])
        rg.factor(f"f{i}", str(name), contrib).link(f"f{i}", "act", "influences", contrib)
    rg.link("act", "out", "causes", chosen.get("yield_mean"))
    b.reasoning(rg)
    # alternatives from the ranking
    for r in ranking:
        if r.get("action") != action and r.get("feasible", True):
            b.add_alternative(r.get("action"), label=r.get("label", ""),
                              expected_yield=r.get("yield_mean"),
                              expected_gain=r.get("profit_index"),
                              expected_cost=r.get("water_litres"),
                              why_not="lower risk-adjusted utility")
    # trace from governance gates + engines
    for eng in d.get("engine_health", []):
        b.add_trace("engine", f"{eng} evaluated")
    for g in (d.get("governance", {}) or {}).get("gates", []):
        b.add_trace("governance", f"{g['gate']}: {'passed' if g['passed'] else 'FAILED'}")
    b.cite("water_balance", "fao56", "fao33")
    return b.build()
