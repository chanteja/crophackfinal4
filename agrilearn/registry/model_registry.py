"""
agrilearn/registry/model_registry.py — checkpoint, promote, rollback.

A "model" here is the *entire learner state*: every learned parameter, the
bandit's sufficient statistics, the online-calibration state, the drift
reference distribution, and the knowledge-graph edges. ``snapshot`` freezes all
of that into an immutable, restorable ``ModelVersion``; ``rollback`` restores a
previous version atomically. This is what makes continual learning *safe*: an
update that regresses on evaluation can be undone in one call.

Versions form a lineage (``parent``) and carry the metrics they were promoted
on, so the whole improvement history is auditable.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Optional

from agrilearn.repositories.base import (
    KGEdge, LearnedParam, ModelVersion, PlatformRepo, PolicyState,
)

_REFERENCE_BLOB = "drift_reference"
_ONLINE_CAL_BLOB = "online_calibration"


class ModelRegistry:
    def __init__(self, repo: PlatformRepo) -> None:
        self.repo = repo

    # ── capture / restore ────────────────────────────────────────────────
    def _capture(self) -> dict[str, Any]:
        return {
            "params": [asdict(p) for p in self.repo.all_params()],
            "policies": [asdict(self.repo.get_policy(k))
                         for k in list(getattr(self.repo, "_policies", {}))],
            "edges": [asdict(e) for e in self.repo.all_edges()],
            "online_calibration": self.repo.get_blob(_ONLINE_CAL_BLOB),
            "drift_reference": self.repo.get_blob(_REFERENCE_BLOB),
        }

    def _restore(self, artifact: dict[str, Any]) -> None:
        # params
        for pd in artifact.get("params", []):
            self.repo.put_param(LearnedParam(**pd))
        # policies
        for st in artifact.get("policies", []):
            if st:
                self.repo.put_policy(PolicyState(**st))
        # edges
        for ed in artifact.get("edges", []):
            self.repo.upsert_edge(KGEdge(**ed))
        # blobs
        if artifact.get("online_calibration") is not None:
            self.repo.put_blob(_ONLINE_CAL_BLOB, artifact["online_calibration"])
        if artifact.get("drift_reference") is not None:
            self.repo.put_blob(_REFERENCE_BLOB, artifact["drift_reference"])

    # ── registry ops ─────────────────────────────────────────────────────
    def _next_version(self) -> int:
        versions = [m.version for m in self.repo.all_model_versions()]
        return (max(versions) + 1) if versions else 1

    def snapshot(self, *, metrics: Optional[dict] = None, status: str = "candidate",
                 notes: str = "") -> ModelVersion:
        """Freeze the current learner state as a new version."""
        mv = ModelVersion(version=self._next_version(), status=status,
                          artifact=self._capture(), metrics=metrics or {},
                          parent=self.repo.active_version(), notes=notes)
        self.repo.add_model_version(mv)
        return mv

    def promote(self, version: int) -> ModelVersion:
        """Mark a version active (archiving the previous active one)."""
        mv = self.repo.get_model_version(version)
        if mv is None:
            raise ValueError(f"unknown version {version}")
        prev = self.repo.active_version()
        if prev is not None and prev != version:
            old = self.repo.get_model_version(prev)
            if old:
                old.status = "archived"
        mv.status = "active"
        self.repo.set_active_version(version)
        return mv

    def rollback(self, to_version: Optional[int] = None) -> ModelVersion:
        """Restore a previous version's state and make it active.

        Defaults to the parent of the current active version (undo last update).
        """
        if to_version is None:
            active = self.repo.active_version()
            cur = self.repo.get_model_version(active) if active is not None else None
            to_version = cur.parent if cur and cur.parent is not None else active
        target = self.repo.get_model_version(to_version) if to_version is not None else None
        if target is None:
            raise ValueError("no version to roll back to")
        # mark the version we're leaving as rolled_back
        active = self.repo.active_version()
        if active is not None and active != to_version:
            cur = self.repo.get_model_version(active)
            if cur:
                cur.status = "rolled_back"
        self._restore(target.artifact)
        target.status = "active"
        self.repo.set_active_version(to_version)
        return target

    def active(self) -> Optional[ModelVersion]:
        v = self.repo.active_version()
        return self.repo.get_model_version(v) if v is not None else None

    def history(self) -> list[dict[str, Any]]:
        return [{"version": m.version, "status": m.status, "parent": m.parent,
                 "metrics": m.metrics, "notes": m.notes, "created_at": m.created_at}
                for m in self.repo.all_model_versions()]
