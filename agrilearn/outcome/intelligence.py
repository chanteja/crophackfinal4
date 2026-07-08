"""
agrilearn/outcome/intelligence.py — online credit assignment.

When an outcome lands, ``ingest`` fans it out to every learner *immediately*:

  1. decision memory  ← reward (so future recall reflects it)
  2. contextual bandit ← (context, action, reward)      [only if attributable]
  3. knowledge graph   ← action→context effectiveness, crop→disease incidence
  4. learning event    ← reward + outcome (queued for batch param learning)

This is the "every decision improves future decisions" guarantee, made
concrete: a single farmer's report updates the memory, the policy, and the
graph within milliseconds, and is also banked for the nightly parameter refit.
"""

from __future__ import annotations

from typing import Any

from agrilearn.knowledge_graph.graph import KnowledgeGraph
from agrilearn.knowledge_graph.schema import Rel, action as kg_action, crop as kg_crop, \
    disease as kg_disease, region as kg_region
from agrilearn.memory.decision_memory import DecisionMemory
from agrilearn.outcome.reward import compute_reward
from agrilearn.policy.bandit import LinUCBBandit
from agrilearn.repositories.base import PlatformRepo


class OutcomeIntelligence:
    def __init__(self, repo: PlatformRepo, *, memory: DecisionMemory,
                 bandit: LinUCBBandit, kg: KnowledgeGraph) -> None:
        self.repo = repo
        self.memory = memory
        self.bandit = bandit
        self.kg = kg

    def ingest(self, decision_id: str, outcome: dict[str, Any]) -> dict[str, Any]:
        ev = self.repo.get_event(decision_id)
        if ev is None:
            return {"error": "unknown decision", "decision_id": decision_id}

        reward = compute_reward(outcome, ev.predicted)
        self.repo.attach_reward(decision_id, reward.value, outcome)

        # 1. decision memory
        self.memory.record_outcome(decision_id, reward.value, outcome)

        applied = {"reward": reward.value, "attributable": reward.attributable,
                   "updates": []}

        ctx_vec = ev.predicted.get("context_vector")
        # 2. bandit (only when the action was actually taken)
        if reward.attributable and ev.action_key and ctx_vec:
            self.bandit.update(ctx_vec, ev.action_key, reward.value)
            self.bandit.save()
            applied["updates"].append("bandit")

        crop_name = ev.context.get("crop")
        stage_name = ev.context.get("growth_stage") or ev.context.get("stage")
        district = ev.context.get("district")

        # 3a. KG: action effectiveness for this (crop, stage)
        if reward.attributable and ev.action_key and crop_name and stage_name:
            self.kg.observe(kg_action(ev.action_key), Rel.EFFECTIVE_FOR,
                            f"crop:{crop_name}|stage:{stage_name}",
                            success=reward.value)
            applied["updates"].append("kg:effective_for")

        # 3b. KG: crop→disease incidence + region observation
        if outcome.get("disease_occurred") and outcome.get("disease_observed"):
            dz = outcome["disease_observed"]
            if crop_name:
                self.kg.observe(kg_crop(crop_name), Rel.SUSCEPTIBLE_TO,
                                kg_disease(dz), success=1.0)
                applied["updates"].append("kg:susceptible_to")
            if district:
                self.kg.observe(kg_disease(dz), Rel.OBSERVED_IN,
                                kg_region(district), success=1.0)
                applied["updates"].append("kg:observed_in")

        return applied
