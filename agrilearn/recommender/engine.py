"""
agrilearn/recommender/engine.py — the continuously evolving recommender.

Two-phase, so safety is never bypassed:

    suggest(state, decision)  → pure: fuse model utility + bandit UCB + memory
                                neighbour reward into a RecommendationResult
                                (chosen action + provenance). NO writes, NO
                                side effects. The caller (pipeline) re-validates
                                any override through governance before adopting.

    commit(state, decision)   → the two flywheel writes for the FINAL action:
                                feature snapshot + memory record + append-only
                                LearningEvent. This is the concrete
                                "every recommendation becomes training data" step.

At cold start ``learn_weight`` ≈ 0, so ``suggest`` returns exactly the model's
choice and the system behaves like V20. It only diverges once learning has
earned statistical trust — and even then only among feasible, non-vetoed actions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from agrilearn.feature_store.registry import assemble, vectorize
from agrilearn.feature_store.store import FeatureStore
from agrilearn.memory.decision_memory import DecisionMemory
from agrilearn.memory.embeddings import embed_vector
from agrilearn.policy.policy_engine import PolicyEngine
from agrilearn.repositories.base import LearningEvent


@dataclass
class RecommendationResult:
    model_action: Optional[str]
    final_action: Optional[str]
    mode: str
    changed: bool
    provenance: dict[str, Any] = field(default_factory=dict)


def _context(state) -> dict[str, Any]:
    return {"crop": state.crop, "growth_stage": state.growth_stage,
            "district": state.district, "soil_type": state.soil_type,
            "irrigation_method": state.irrigation_method}


class LearningRecommender:
    def __init__(self, *, feature_store: FeatureStore, memory: DecisionMemory,
                 policy: PolicyEngine, repo) -> None:
        self.fs = feature_store
        self.memory = memory
        self.policy = policy
        self.repo = repo

    # ── phase 1: pure suggestion ─────────────────────────────────────────
    def suggest(self, state, decision) -> RecommendationResult:
        vec = vectorize(assemble(state))
        emb = embed_vector(vec)
        feasible = [r for r in decision.ranking if r.get("feasible")]
        model_utility = {r["action"]: float(r["utility"] or 0.0) for r in feasible}
        model_action = decision.action.key if decision.action else None

        res = RecommendationResult(model_action=model_action,
                                   final_action=model_action,
                                   mode="model_only", changed=False)
        if model_action is None or not model_utility:
            return res

        prior = self.memory.neighbor_prior(emb, k=12, where={"crop": state.crop})
        neighbor_reward = {a: s["mean_reward"] for a, s in prior.action_stats.items()}
        pd = self.policy.decide(vec, model_utility=model_utility,
                                neighbor_reward=neighbor_reward,
                                neighbor_n=prior.n_neighbors,
                                model_choice=model_action)
        if pd.chosen_action in model_utility:
            res.final_action = pd.chosen_action
            res.mode = pd.mode
            res.changed = pd.chosen_action != model_action
        res.provenance = {"blended": pd.blended, "policy": pd.evidence,
                          "neighbor_prior": prior.action_stats,
                          "neighbor_n": prior.n_neighbors,
                          "mean_similarity": prior.mean_similarity}
        return res

    # ── phase 2: durable writes for the final action ─────────────────────
    def commit(self, state, decision, *, provenance: Optional[dict] = None) -> None:
        vec = vectorize(assemble(state))
        emb = embed_vector(vec)
        did = decision.decision_id
        final_action = decision.action.key if decision.action else None

        self.fs.snapshot(state, did)
        self.memory.remember(did, emb, _context(state), final_action)

        predicted = {
            "context_vector": vec,
            "disease_prob": (sum(state.disease.probs.values())
                             if state.disease.probs else 0.0),
            "yield_frac": (state.expected_yield_frac.value
                           if state.expected_yield_frac else None),
            "soil_moisture": (state.soil_moisture.value
                              if state.soil_moisture else None),
            "forecast_rain_mm": (state.forecast_rain_mm.value
                                 if state.forecast_rain_mm else None),
        }
        self.repo.append_event(LearningEvent(
            decision_id=did, context=_context(state), action_key=final_action,
            predicted=predicted))

    # convenience: suggest + commit with no override semantics
    def observe_and_recommend(self, state, decision) -> RecommendationResult:
        res = self.suggest(state, decision)
        self.commit(state, decision, provenance=res.provenance)
        return res
