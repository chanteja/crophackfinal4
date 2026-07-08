"""
agrilearn/service.py — the composition root (dependency-injection wiring).

One object builds the whole flywheel from a single repository, so callers never
touch subsystem internals. Swap the repo (InMemory ↔ Postgres) and nothing else
changes. This is also where feature-vector dimensionality is fixed once and
shared with the bandit.
"""

from __future__ import annotations

from typing import Any, Optional

from agrilearn.feature_store.registry import VECTOR_NAMES
from agrilearn.feature_store.store import FeatureStore
from agrilearn.knowledge_graph.graph import KnowledgeGraph
from agrilearn.memory.decision_memory import DecisionMemory
from agrilearn.outcome.intelligence import OutcomeIntelligence
from agrilearn.outcome.training import TrainingPipeline, TrainingReport
from agrilearn.params.param_store import ParamStore, LearnedConstants
from agrilearn.policy.bandit import LinUCBBandit
from agrilearn.policy.policy_engine import PolicyEngine
from agrilearn.recommender.engine import LearningRecommender, RecommendationResult
from agrilearn.registry.model_registry import ModelRegistry
from agrilearn.drift.feature_drift import FeatureDriftDetector
from agrilearn.continual.evaluator import OutcomeEvaluator
from agrilearn.continual.loop import ContinualLearner
from agrilearn.continual.scheduler import RetrainingScheduler
from agrilearn.repositories.base import (
    DriftReport, EvaluationRecord, InMemoryRepo, PlatformRepo,
)


class LearningPlatform:
    def __init__(self, repo: Optional[PlatformRepo] = None, *,
                 bandit_alpha: float = 0.6, seed_kg: bool = True) -> None:
        self.repo = repo or InMemoryRepo()
        self.dim = len(VECTOR_NAMES)
        self.feature_store = FeatureStore(self.repo)
        self.params = ParamStore(self.repo)
        self.constants = LearnedConstants(self.params)
        self.memory = DecisionMemory(self.repo)
        self.bandit = LinUCBBandit(self.dim, self.repo, alpha=bandit_alpha)
        self.policy = PolicyEngine(self.bandit)
        self.kg = KnowledgeGraph(self.repo)
        if seed_kg:
            self.kg.seed()
        self.outcome = OutcomeIntelligence(self.repo, memory=self.memory,
                                           bandit=self.bandit, kg=self.kg)
        self.recommender = LearningRecommender(
            feature_store=self.feature_store, memory=self.memory,
            policy=self.policy, repo=self.repo)
        self.trainer = TrainingPipeline(self.repo, self.params)
        # ── V22: continuous self-improvement layer ───────────────────────
        self.registry = ModelRegistry(self.repo)
        self.evaluator = OutcomeEvaluator()
        self.feature_drift = FeatureDriftDetector()
        self.continual = ContinualLearner(self.repo, outcome=self.outcome)
        self.scheduler = RetrainingScheduler(self)

    # ── flywheel API ─────────────────────────────────────────────────────
    def on_decision(self, state, decision) -> RecommendationResult:
        """Post-process a V20 Decision: learn-augment + record as training data."""
        return self.recommender.observe_and_recommend(state, decision)

    def on_outcome(self, decision_id: str, outcome: dict[str, Any]) -> dict[str, Any]:
        """Ingest an observed outcome → fan out updates to every learner."""
        return self.outcome.ingest(decision_id, outcome)

    def train(self) -> TrainingReport:
        """Batch refit of scoped learned parameters from banked outcomes."""
        return self.trainer.run()

    def flywheel_stats(self) -> dict[str, Any]:
        mems = self.repo.all_memories()
        resolved = [m for m in mems if m.reward is not None]
        events = list(getattr(self.repo, "_events", {}).values()) \
            if hasattr(self.repo, "_events") else []
        return {
            "decisions_remembered": len(mems),
            "outcomes_resolved": len(resolved),
            "learning_events": len(events),
            "learned_params": len(self.repo.all_params()),
            "kg": self.kg.stats(),
            "bandit_updates": (self.repo.get_policy(self.bandit.key).n_updates
                               if self.repo.get_policy(self.bandit.key) else 0),
            "feature_dim": self.dim,
            "active_model_version": self.repo.active_version(),
            "model_versions": len(self.repo.all_model_versions()),
            "recent_drift_flags": sum(1 for d in self.repo.recent_drift_reports(limit=20) if d.drifted),
            "online_calibration_n": self.continual.calibrator.n,
            "model_drift_ph": self.continual.drift.ph_stat,
        }

    # ── V22: continuous self-improvement API ─────────────────────────────
    def ingest_feedback(self, decision_id: str, ground_truth: dict[str, Any]) -> dict[str, Any]:
        """Ground-truth → online learning (reward, calibration, drift). The fast
        leg of the self-improving loop; safe to call on every farmer report."""
        return self.continual.ingest_feedback(decision_id, ground_truth).as_dict()

    def evaluate(self, window: int = 200) -> dict[str, Any]:
        """Evaluate recent decisions against ground truth; persist the record."""
        events = [e for e in getattr(self.repo, "_events", {}).values()
                  if e.reward is not None]
        events = sorted(events, key=lambda e: e.ts)[-window:]
        m = self.evaluator.evaluate(events)
        self.repo.add_evaluation(EvaluationRecord(
            metrics=m.as_dict(), model_version=self.repo.active_version(), n=m.n))
        return m.as_dict()

    def refresh_drift_reference(self, window: int = 500) -> int:
        """Freeze the current feature distribution as the drift reference."""
        frame = self.feature_store.training_frame()
        vectors = [vec for _, vec in frame][-window:]
        ref = self.feature_drift.build_reference(vectors)
        self.repo.put_blob("drift_reference", ref)
        return len(vectors)

    def check_feature_drift(self, window: int = 200) -> dict[str, Any]:
        """Compare the recent feature distribution to the frozen reference."""
        ref = self.repo.get_blob("drift_reference")
        frame = self.feature_store.training_frame()
        current = [vec for _, vec in frame][-window:]
        res = self.feature_drift.detect(ref or {}, current)
        if res.max_psi > 0:
            self.repo.add_drift_report(DriftReport(
                kind="feature", score=res.max_psi,
                threshold=self.feature_drift.threshold, drifted=res.drifted,
                model_version=self.repo.active_version(),
                detail={"mean_psi": res.mean_psi, "top": res.top}))
        return {"drifted": res.drifted, "max_psi": res.max_psi,
                "mean_psi": res.mean_psi, "top": res.top}

    def self_improve_step(self, now: float | None = None) -> dict[str, Any]:
        """One control cycle: feature-drift check → guard/rollback → retrain."""
        self.check_feature_drift()
        return self.scheduler.step(now)

    def calibrate_online(self, prob: float) -> float:
        return self.continual.calibrate_online(prob)
