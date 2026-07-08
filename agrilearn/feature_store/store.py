"""
agrilearn/feature_store/store.py — online + offline feature store.

- ``snapshot(state, decision_id)``  writes a point-in-time feature vector
  (offline/training layer) and updates the entity's latest vector (online
  serving layer). Called once per decision — this is step 1 of the flywheel.
- ``online(entity_id)``  fetches the freshest vector for low-latency serving.
- ``training_frame(since)``  yields (vector, names) rows for batch learners.
"""

from __future__ import annotations

from typing import Optional

from agrilearn.feature_store.registry import (
    VECTOR_NAMES, assemble, vectorize,
)
from agrilearn.repositories.base import FeatureSnapshot, PlatformRepo


class FeatureStore:
    version = "v1"

    def __init__(self, repo: PlatformRepo) -> None:
        self.repo = repo

    def snapshot(self, state, decision_id: str) -> FeatureSnapshot:
        raw = assemble(state)
        vec = vectorize(raw)
        # store both the human-readable raw dict and the numeric vector
        features = {f"raw::{k}": v for k, v in raw.items()}
        features.update({f"vec::{i}": x for i, x in enumerate(vec)})
        entity_id = getattr(state, "farm_id", "") or f"anon:{decision_id[:8]}"
        snap = FeatureSnapshot(entity_id=entity_id, decision_id=decision_id,
                               features=features, feature_set_version=self.version)
        self.repo.put_feature_snapshot(snap)
        return snap

    def online(self, entity_id: str) -> Optional[list[float]]:
        snap = self.repo.latest_feature_snapshot(entity_id)
        if not snap:
            return None
        return self._vec(snap)

    def training_frame(self, since: float = 0.0) -> list[tuple[str, list[float]]]:
        return [(s.decision_id, self._vec(s))
                for s in self.repo.feature_snapshots(since)]

    @staticmethod
    def _vec(snap: FeatureSnapshot) -> list[float]:
        n = len([k for k in snap.features if k.startswith("vec::")])
        return [float(snap.features.get(f"vec::{i}", 0.0)) for i in range(n)]

    @staticmethod
    def vector_names() -> list[str]:
        return list(VECTOR_NAMES)
