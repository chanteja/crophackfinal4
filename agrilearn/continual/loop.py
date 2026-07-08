"""
agrilearn/continual/loop.py — the closed self-improving loop, per outcome.

Implements the requested cycle for a single piece of ground truth:

    Observation → Decision → Farmer Action → Ground Truth →
    Evaluation → Online Learning → Model Update → Better Decision

``ingest_feedback`` is the "Ground Truth → Online Learning" hop:
  1. reward computation + fan-out to memory/bandit/KG (outcome intelligence)
  2. ONLINE calibration update (Platt) from the disease label
  3. model-drift update (Page-Hinkley) on the error signal
  4. drift reporting when a change is detected

It holds the online-calibration and model-drift state, persisting both to repo
blobs so they survive restarts and are captured in model checkpoints. Batch
model updates and promotion/rollback are the scheduler's job (scheduler.py);
this file is the fast online leg that runs on every farmer report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from agrilearn.continual.online_calibration import OnlineCalibrator
from agrilearn.drift.model_drift import ModelDriftDetector
from agrilearn.outcome.intelligence import OutcomeIntelligence
from agrilearn.repositories.base import DriftReport, PlatformRepo

_CAL_BLOB = "online_calibration"
_DRIFT_BLOB = "model_drift"


@dataclass
class FeedbackResult:
    decision_id: str
    reward: Optional[float] = None
    attributable: bool = True
    online_updates: list[str] = field(default_factory=list)
    model_drift: bool = False
    ph_stat: float = 0.0
    ece: Optional[float] = None
    error: Optional[str] = None

    def as_dict(self) -> dict[str, Any]:
        return {"decision_id": self.decision_id, "reward": self.reward,
                "attributable": self.attributable, "online_updates": self.online_updates,
                "model_drift": self.model_drift, "ph_stat": self.ph_stat,
                "ece": self.ece, "error": self.error}


class ContinualLearner:
    def __init__(self, repo: PlatformRepo, *, outcome: OutcomeIntelligence) -> None:
        self.repo = repo
        self.outcome = outcome
        self.calibrator = OnlineCalibrator.from_dict(repo.get_blob(_CAL_BLOB))
        self.drift = ModelDriftDetector.from_dict(repo.get_blob(_DRIFT_BLOB))

    # ── the online leg of the loop ────────────────────────────────────────
    def ingest_feedback(self, decision_id: str,
                        ground_truth: dict[str, Any]) -> FeedbackResult:
        ev = self.repo.get_event(decision_id)
        if ev is None:
            return FeedbackResult(decision_id, error="unknown decision")

        # 1. reward + fan-out (memory, bandit, KG) via outcome intelligence
        applied = self.outcome.ingest(decision_id, ground_truth)
        res = FeedbackResult(decision_id, reward=applied.get("reward"),
                             attributable=applied.get("attributable", True),
                             online_updates=list(applied.get("updates", [])))

        # 2. ONLINE calibration from the disease label
        pred = ev.predicted.get("disease_prob")
        occurred = ground_truth.get("disease_occurred")
        if pred is not None and occurred is not None:
            self.calibrator.update(float(pred), 1.0 if occurred else 0.0)
            self.repo.put_blob(_CAL_BLOB, self.calibrator.to_dict())
            res.online_updates.append("online_calibration")
            res.ece = self.calibrator.ece()

        # 3. model-drift on the error signal (1 − reward)
        if res.reward is not None:
            error = max(0.0, 1.0 - float(res.reward))
            res.model_drift = self.drift.update(error)
            res.ph_stat = self.drift.ph_stat
            self.repo.put_blob(_DRIFT_BLOB, self.drift.to_dict())
            if res.model_drift:
                self.repo.add_drift_report(DriftReport(
                    kind="model", score=self.drift.ph_stat, threshold=self.drift.lam,
                    drifted=True, model_version=self.repo.active_version(),
                    detail={"recent_mean_error": self.drift.recent_mean()}))
        return res

    def calibrate_online(self, prob: float) -> float:
        return self.calibrator.calibrate(prob)

    def reset_drift(self) -> None:
        self.drift.reset()
        self.repo.put_blob(_DRIFT_BLOB, self.drift.to_dict())
