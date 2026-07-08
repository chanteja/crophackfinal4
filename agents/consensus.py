"""
agents/consensus.py — the Consensus Engine (final recommendation).

The recommendation is *assembled from the collaboration*, never authored by one
engine. Consensus:

  • fixes each decision topic to its arbitrated winner (or the sole claim);
  • gathers advisory claims (schemes, agronomy, risk, rain, market) verbatim;
  • sequences everything via the Planning Agent's priority into a farmer-facing plan;
  • computes a consensus confidence from inter-agent agreement × contributing
    confidence × health, penalised by unresolved dissent;
  • records dissent and the full contributor/conflict/resolution trace so the
    answer is explainable down to which agent said what and why it won.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from agents.arbitration import Resolution
from agents.conflict import DECISION_TOPICS
from agents.core.contracts import AgentProposal

_PLAN_ORDER = ["irrigation", "disease_risk", "agronomy", "scheme", "sell_timing"]


@dataclass
class FinalRecommendation:
    primary_action: Optional[str]
    decisions: dict[str, Any] = field(default_factory=dict)
    advisories: dict[str, Any] = field(default_factory=dict)
    plan: list[dict[str, Any]] = field(default_factory=list)
    confidence: float = 0.0
    dissent: list[dict[str, Any]] = field(default_factory=list)
    contributors: list[str] = field(default_factory=list)
    explanation: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"primary_action": self.primary_action, "decisions": self.decisions,
                "advisories": self.advisories, "plan": self.plan,
                "confidence": self.confidence, "dissent": self.dissent,
                "contributors": self.contributors, "explanation": self.explanation}


class ConsensusEngine:
    def build(self, proposals: list[AgentProposal], resolutions: list[Resolution],
              ctx, *, negotiation_log: Optional[list] = None) -> FinalRecommendation:
        resolved = {r.topic: r for r in resolutions}
        contributors = [p.agent for p in proposals if p.confidence > 0]

        # ── decision topics → final stance + per-topic confidence ──────────
        decisions: dict[str, Any] = {}
        topic_conf: dict[str, float] = {}
        for topic in DECISION_TOPICS:
            claims = [(p, c) for p in proposals for c in p.claims if c.topic == topic]
            if not claims:
                continue
            if topic in resolved:
                r = resolved[topic]
                total = sum(r.scores.values()) or 1.0
                agreement = r.scores.get(r.winner_stance, 0.0) / total
                best_conf = max((c.confidence for p, c in claims
                                 if c.stance == r.winner_stance), default=0.5)
                decisions[topic] = r.winner_stance
                topic_conf[topic] = round(0.5 * agreement + 0.5 * best_conf, 3)
            else:
                p, c = max(claims, key=lambda pc: pc[1].confidence * pc[0].health)
                decisions[topic] = c.stance
                topic_conf[topic] = round(c.confidence * p.health, 3)

        # ── advisory claims (accumulate, no conflict) ──────────────────────
        advisories: dict[str, Any] = {}
        for p in proposals:
            for c in p.claims:
                if c.topic in ("scheme", "agronomy", "risk_level", "rain_forecast"):
                    advisories[c.topic] = {"value": c.stance, "by": p.agent,
                                           "confidence": c.confidence, "data": c.data}

        primary = decisions.get("irrigation")

        # ── consensus confidence ───────────────────────────────────────────
        prim_conf = topic_conf.get("irrigation", 0.5)
        dissent = self._dissent(resolutions)
        penalty = 0.05 * len([d for d in dissent if d["topic"] == "irrigation"])
        confidence = round(max(0.05, min(0.99, prim_conf - penalty)), 3)

        # ── plan (Planning-agent order) ────────────────────────────────────
        plan = self._plan(decisions, advisories, ctx, proposals)

        explanation = {
            "proposals": [{"agent": p.agent, "confidence": p.confidence,
                           "health": round(p.health, 3),
                           "claims": [{"topic": c.topic,
                                       "stance": c.stance if not isinstance(c.stance, list)
                                       else f"[{len(c.stance)} items]",
                                       "confidence": c.confidence, "why": c.rationale}
                                      for c in p.claims],
                           "objections": p.objections}
                          for p in proposals],
            "conflicts_resolved": [{"topic": r.topic, "winner": r.winner_stance,
                                    "scores": r.scores, "rationale": r.rationale,
                                    "contributions": r.contributions}
                                   for r in resolutions],
            "negotiation": negotiation_log or [],
            "topic_confidence": topic_conf,
        }
        return FinalRecommendation(
            primary_action=primary, decisions=decisions, advisories=advisories,
            plan=plan, confidence=confidence, dissent=dissent,
            contributors=contributors, explanation=explanation)

    @staticmethod
    def _dissent(resolutions: list[Resolution]) -> list[dict[str, Any]]:
        out = []
        for r in resolutions:
            for stance, score in r.scores.items():
                if stance != r.winner_stance and score > 0:
                    out.append({"topic": r.topic, "minority_stance": stance,
                                "weight": score})
        return out

    @staticmethod
    def _plan(decisions, advisories, ctx, proposals) -> list[dict[str, Any]]:
        plan_conf = next((p for p in proposals if p.agent == "planning"), None)
        horizon = (plan_conf.explanation.get("horizon_days", 7) if plan_conf else 7)
        steps = []
        step_no = 1
        for topic in _PLAN_ORDER:
            if topic in decisions:
                steps.append({"step": step_no, "topic": topic,
                              "action": decisions[topic]})
                step_no += 1
            elif topic in advisories:
                steps.append({"step": step_no, "topic": topic,
                              "action": advisories[topic]["value"]})
                step_no += 1
        return [{"horizon_days": horizon}] + steps
