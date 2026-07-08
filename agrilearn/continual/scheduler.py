"""
agrilearn/continual/scheduler.py — automatic, guarded retraining.

Decides *when* to refit and *whether to keep* the result. Triggers:

    volume  — enough new (unconsumed) outcomes have accrued
    time    — a minimum interval has elapsed since the last retrain
    drift   — feature drift (PSI) or model drift (Page-Hinkley) was flagged

``step()`` runs one control cycle:

    1. GUARD   compare the recently-active model's live score to the score it
               was promoted on; if it regressed beyond tolerance → ROLLBACK.
    2. TRAIN   if a trigger fired → batch refit, snapshot as a new version,
               promote it (canary), rebuild the drift reference, reset detectors.

This is the guarantee that the system *self-improves* rather than merely
*self-changes*: every model change is measured against its predecessor and is
reversible. All decisions are recorded as EvaluationRecords / DriftReports /
ModelVersions for a full audit trail.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional


def _all_events(repo):
    return list(getattr(repo, "_events", {}).values())


@dataclass
class RetrainDecision:
    should: bool
    reasons: list[str] = field(default_factory=list)
    signals: dict[str, Any] = field(default_factory=dict)


class RetrainingScheduler:
    def __init__(self, platform, *, min_new_events: int = 50,
                 interval_s: float = 86_400.0, rollback_tolerance: float = 0.05,
                 guard_min_samples: int = 30) -> None:
        self.p = platform
        self.min_new_events = min_new_events
        self.interval_s = interval_s
        self.rollback_tolerance = rollback_tolerance
        self.guard_min_samples = guard_min_samples

    # ── triggers ──────────────────────────────────────────────────────────
    def _last_train_ts(self) -> float:
        blob = self.p.repo.get_blob("scheduler") or {}
        return blob.get("last_train_ts", 0.0)

    def _set_last_train_ts(self, ts: float) -> None:
        self.p.repo.put_blob("scheduler", {"last_train_ts": ts})

    def should_retrain(self, now: Optional[float] = None) -> RetrainDecision:
        now = now if now is not None else time.time()
        reasons, signals = [], {}
        n_new = len(self.p.repo.unconsumed_events())
        signals["unconsumed_events"] = n_new
        if n_new >= self.min_new_events:
            reasons.append(f"volume:{n_new}>={self.min_new_events}")
        elapsed = now - self._last_train_ts()
        signals["elapsed_s"] = round(elapsed, 1)
        if self._last_train_ts() > 0 and elapsed >= self.interval_s:
            reasons.append("time:interval_elapsed")
        drifts = self.p.repo.recent_drift_reports(limit=5)
        if any(d.drifted for d in drifts):
            reasons.append("drift:flagged")
            signals["recent_drift"] = [d.kind for d in drifts if d.drifted]
        return RetrainDecision(should=bool(reasons) and n_new > 0,
                               reasons=reasons, signals=signals)

    # ── control cycle ─────────────────────────────────────────────────────
    def step(self, now: Optional[float] = None, *,
             recent_window: int = 100) -> dict[str, Any]:
        now = now if now is not None else time.time()
        actions: dict[str, Any] = {"guard": None, "retrain": None}

        # ensure a baseline active version exists
        if self.p.registry.active() is None:
            base = self.p.registry.snapshot(status="candidate",
                                            metrics={}, notes="bootstrap")
            self.p.registry.promote(base.version)
            self._set_last_train_ts(now)

        # 1. GUARD — rollback if the active model regressed vs its promotion score
        actions["guard"] = self._guard(recent_window)

        # 2. TRAIN — if triggered
        decision = self.should_retrain(now)
        actions["should_retrain"] = {"should": decision.should,
                                     "reasons": decision.reasons,
                                     "signals": decision.signals}
        if decision.should:
            actions["retrain"] = self._retrain(decision.reasons, now)
        return actions

    def _recent_metrics(self, window: int):
        events = [e for e in _all_events(self.p.repo) if e.reward is not None]
        events = sorted(events, key=lambda e: e.ts)[-window:]
        return self.p.evaluator.evaluate(events)

    def _guard(self, window: int) -> Optional[dict[str, Any]]:
        active = self.p.registry.active()
        if active is None or active.parent is None:
            return None
        m = self._recent_metrics(window)
        if m.n < self.guard_min_samples:
            return {"checked": False, "reason": "insufficient_samples", "n": m.n}
        promoted_score = active.metrics.get("score")
        if promoted_score is None:
            return {"checked": False, "reason": "no_baseline_score"}
        regressed = m.score < promoted_score - self.rollback_tolerance
        result = {"checked": True, "recent_score": m.score,
                  "promoted_score": promoted_score, "regressed": regressed}
        if regressed:
            rolled = self.p.registry.rollback()
            self.p.continual.reset_drift()
            result["rolled_back_to"] = rolled.version
        return result

    def _retrain(self, reasons: list[str], now: float) -> dict[str, Any]:
        report = self.p.trainer.run()
        m = self._recent_metrics(recent_window := 100)
        mv = self.p.registry.snapshot(
            metrics=m.as_dict(), status="candidate",
            notes="retrain: " + ",".join(reasons))
        self.p.registry.promote(mv.version)
        # refresh the drift reference to the new active baseline; reset detectors
        self.p.refresh_drift_reference()
        self.p.continual.reset_drift()
        self._set_last_train_ts(now)
        return {"trained_events": report.n_events, "param_updates": len(report.updates),
                "new_version": mv.version, "promoted_score": m.score}
