"""explain/adapters/causal_adapter.py — V25 causal 'why' → Explanation."""
from __future__ import annotations

from typing import Any

from explain.builder import ExplanationBuilder
from explain.reasoning_graph import ReasoningGraphBuilder
from explain.schema import Explanation


def from_causal(why: dict[str, Any], *, model_name: str = "v25_causal_engine",
                model_version: str = "25.0", decision_id: str | None = None
                ) -> Explanation:
    causes = why.get("root_causes", [])
    rec = why.get("recommended_intervention") or {}
    but_for = why.get("but_for_cause")
    b = ExplanationBuilder(model_name=model_name, model_version=model_version,
                           decision_id=decision_id)
    action = rec.get("cause")
    b.recommend(f"address:{action}" if action else f"address:{but_for}",
                label=f"Fix {action or but_for}", summary=why.get("answer", ""))
    top_share = causes[0]["share"] if causes else 0.0
    b.confidence(round(0.5 + 0.5 * top_share, 3), "counterfactual_attribution", calibrated=True)
    factual = why.get("factual", 0.0)
    b.uncertainty([max(0.0, factual - 0.05), min(1.0, factual + 0.05)],
                  sources=["structural_causal_model"])
    if rec:
        b.expected(yield_frac=rec.get("projected"))
    b.risk("high" if factual < 0.5 else "moderate" if factual < 0.75 else "low",
           score=round(1 - factual, 3),
           factors=[f"outcome currently {factual:.2f}"])
    # evidence + reasoning from causal chains
    rg = ReasoningGraphBuilder().outcome("out", why.get("outcome", "yield"), factual)
    for i, c in enumerate(causes):
        b.add_evidence(f"c{i}",
                       f"{c['cause']} explains {c['share']*100:.0f}% of the shortfall "
                       f"(repair gain {c['attributable_gain']:+.3f})",
                       kind="factor", value=c.get("current_value"),
                       contribution=c["attributable_gain"], citation_ids=["causal_scm"])
        path = c.get("path", [c["cause"]])
        for j, node in enumerate(path):
            rg.node(f"c{i}_{j}", node, "factor" if j < len(path) - 1 else "outcome")
            if j > 0:
                rg.link(f"c{i}_{j-1}", f"c{i}_{j}", "causes", c["attributable_gain"])
    b.reasoning(rg)
    # alternatives: the other controllable causes
    for c in causes[1:4]:
        b.add_alternative(f"address:{c['cause']}",
                          expected_yield=round(factual + c["attributable_gain"], 3),
                          why_not=f"smaller effect ({c['share']*100:.0f}% of shortfall)")
    b.add_trace("abduction", "inferred farm-specific latent factors from observations")
    b.add_trace("intervention", "computed counterfactual repair for each cause")
    b.add_trace("root_cause", f"ranked causes; but-for cause = {but_for}")
    b.cite("causal_scm", "fao56", "fao33")
    return b.build()
