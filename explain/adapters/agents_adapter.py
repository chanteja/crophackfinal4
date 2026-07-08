"""explain/adapters/agents_adapter.py — V24 multi-agent consensus → Explanation."""
from __future__ import annotations

from typing import Any

from explain.builder import ExplanationBuilder
from explain.reasoning_graph import ReasoningGraphBuilder
from explain.schema import Explanation


def from_agents(rec: dict[str, Any], *, model_name: str = "v24_multi_agent",
                model_version: str = "24.0", decision_id: str | None = None
                ) -> Explanation:
    action = rec.get("primary_action")
    b = ExplanationBuilder(model_name=model_name, model_version=model_version,
                           decision_id=decision_id)
    b.recommend(action, label=str(action),
                summary=f"Consensus of {len(rec.get('contributors', []))} agents.")
    b.confidence(float(rec.get("confidence", 0.0)), "agent_consensus")
    b.uncertainty([0.0, 0.0], sources=["agent_disagreement"])
    ex = rec.get("explanation", {})
    # evidence: each agent's headline claim
    rg = ReasoningGraphBuilder().action("act", str(action))
    for i, p in enumerate(ex.get("proposals", [])):
        claims = p.get("claims", [])
        head = claims[0] if claims else {}
        stmt = (f"{p['agent']} agent: {head.get('topic','?')} → "
                f"{head.get('stance','?')} (conf {p.get('confidence',0):.2f})")
        b.add_evidence(f"a{i}", stmt, kind="peer", contribution=p.get("confidence"),
                       citation_ids=["kg_learned"], provenance=p.get("agent"))
        rg.factor(f"a{i}", p["agent"]).link(f"a{i}", "act", "supports", p.get("confidence"))
    # advisories → evidence
    for topic, adv in (rec.get("advisories") or {}).items():
        b.add_evidence(f"adv_{topic}", f"{topic}: {adv.get('value')}", kind="regional",
                       citation_ids=["regional_network"])
    # alternatives: dissent (minority stances that lost arbitration)
    for d in rec.get("dissent", []):
        b.add_alternative(str(d.get("minority_stance")),
                          why_not=f"lost arbitration on {d.get('topic')} "
                                  f"(weight {d.get('weight',0):.2f})")
    b.reasoning(rg)
    for c in ex.get("conflicts_resolved", []):
        b.add_trace("arbitration", f"{c['topic']}: '{c['winner']}' won "
                                   f"({c.get('rationale','')})")
    if ex.get("negotiation"):
        b.add_trace("negotiation", f"{len(ex['negotiation'])} critique(s) exchanged")
    b.add_trace("consensus", "assembled final recommendation from surviving claims")
    b.cite("kg_learned", "regional_network")
    return b.build()
