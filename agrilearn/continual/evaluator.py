"""
agrilearn/continual/evaluator.py — the outcome evaluator.

Turns a window of *resolved* learning events (decision + ground truth) into a
scalar-comparable quality report: mean reward, disease Brier, Expected
Calibration Error, and advice-acceptance rate. The scheduler compares these
between a candidate and the active model to decide *promote vs rollback* — so
"self-improving" is enforced by measurement, never assumed.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

from agrilearn.repositories.base import LearningEvent


@dataclass
class EvalMetrics:
    n: int = 0
    mean_reward: float | None = None
    disease_brier: float | None = None
    ece: float | None = None
    acceptance_rate: float | None = None
    reliability: list[dict] = field(default_factory=list)

    @property
    def score(self) -> float:
        """Primary comparison metric: higher is better (reward, Brier-penalised)."""
        r = self.mean_reward if self.mean_reward is not None else 0.0
        penalty = self.disease_brier if self.disease_brier is not None else 0.0
        return round(r - 0.3 * penalty, 4)

    def as_dict(self) -> dict[str, Any]:
        return {"n": self.n, "mean_reward": self.mean_reward,
                "disease_brier": self.disease_brier, "ece": self.ece,
                "acceptance_rate": self.acceptance_rate, "score": self.score}


class OutcomeEvaluator:
    def evaluate(self, events: list[LearningEvent]) -> EvalMetrics:
        resolved = [e for e in events if e.reward is not None]
        m = EvalMetrics(n=len(resolved))
        if not resolved:
            return m
        rewards = [e.reward for e in resolved]
        m.mean_reward = round(statistics.fmean(rewards), 4)

        pairs = [(float(e.predicted.get("disease_prob", 0.0)),
                  1.0 if e.outcome.get("disease_occurred") else 0.0)
                 for e in resolved if e.outcome.get("disease_occurred") is not None
                 and e.predicted.get("disease_prob") is not None]
        if pairs:
            m.disease_brier = round(statistics.fmean((p - y) ** 2 for p, y in pairs), 4)
            m.ece, m.reliability = self._ece(pairs)

        followed = [e.outcome.get("action_followed") for e in resolved
                    if e.outcome.get("action_followed") is not None]
        if followed:
            m.acceptance_rate = round(sum(bool(f) for f in followed) / len(followed), 4)
        return m

    @staticmethod
    def _ece(pairs, n_bins: int = 10):
        bins: dict[int, list[float]] = {}
        for p, y in pairs:
            bins.setdefault(min(n_bins - 1, int(p * n_bins)), []).append((p, y))  # type: ignore
        total = len(pairs)
        ece = 0.0
        reliability = []
        for b in sorted(bins):
            ps = [p for p, _ in bins[b]]
            ys = [y for _, y in bins[b]]
            conf = statistics.fmean(ps)
            acc = statistics.fmean(ys)
            ece += (len(ps) / total) * abs(conf - acc)
            reliability.append({"bin": round(b / n_bins, 1), "confidence": round(conf, 3),
                                "accuracy": round(acc, 3), "n": len(ps)})
        return round(ece, 4), reliability
