"""
platform/repositories/base.py — storage protocol + in-memory implementation.

Every learning subsystem depends only on this narrow protocol. The in-memory
implementation makes the entire flywheel testable with zero infrastructure;
`platform/repositories/postgres.py` provides the production adapter with the
identical surface. Records are plain dataclasses that serialise to JSON, so the
Postgres tables can store them as JSONB with no ORM impedance.
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Optional, Protocol, runtime_checkable


# ── Record types (JSON-serialisable) ─────────────────────────────────────────

@dataclass
class FeatureSnapshot:
    """Point-in-time feature vector captured at decision time."""
    entity_id: str                       # farm_id (or synthetic key)
    decision_id: str
    features: dict[str, float]
    feature_set_version: str = "v1"
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class MemoryRecord:
    """A past decision + its context embedding + (eventually) its outcome."""
    decision_id: str
    embedding: list[float]
    context: dict[str, Any]              # human-readable context (crop, stage, district…)
    action_key: Optional[str] = None
    reward: Optional[float] = None       # filled in once outcome is known
    outcome: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class LearnedParam:
    """A single learned parameter, scoped and versioned."""
    name: str                            # e.g. "stress_threshold.mid"
    scope: str                           # e.g. "global" | "crop:Rice" | "district:Warangal"
    value: Any
    n_observations: int = 0
    version: int = 1
    updated_at: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        return f"{self.scope}::{self.name}"


@dataclass
class PolicyState:
    """Sufficient statistics for a contextual-bandit arm (serialised)."""
    key: str                             # bandit id, e.g. "irrigation"
    payload: dict[str, Any] = field(default_factory=dict)
    n_updates: int = 0
    updated_at: float = field(default_factory=time.time)


@dataclass
class KGEdge:
    """A weighted, evidence-counted edge in the agricultural knowledge graph."""
    source: str                          # "crop:Rice"
    relation: str                        # "susceptible_to" | "treated_by" | "co_occurs" ...
    target: str                          # "disease:Blast"
    weight: float = 0.0
    n_observations: int = 0
    context: dict[str, Any] = field(default_factory=dict)
    updated_at: float = field(default_factory=time.time)

    @property
    def key(self) -> str:
        return f"{self.source}|{self.relation}|{self.target}"


@dataclass
class LearningEvent:
    """Append-only training record: every recommendation becomes a row here."""
    decision_id: str
    context: dict[str, Any]
    action_key: Optional[str]
    predicted: dict[str, Any] = field(default_factory=dict)
    reward: Optional[float] = None
    outcome: dict[str, Any] = field(default_factory=dict)
    consumed_by_training: bool = False
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


# ── Continual-learning record types (V22) ───────────────────────────────────

@dataclass
class ModelVersion:
    """An immutable checkpoint of the whole learner state (for rollback)."""
    version: int
    status: str = "candidate"            # candidate | active | archived | rolled_back
    artifact: dict[str, Any] = field(default_factory=dict)   # full restorable state
    metrics: dict[str, Any] = field(default_factory=dict)
    parent: Optional[int] = None
    notes: str = ""
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class EvaluationRecord:
    """Metrics computed over a window of resolved decisions."""
    metrics: dict[str, Any] = field(default_factory=dict)
    model_version: Optional[int] = None
    n: int = 0
    window_start: float = 0.0
    window_end: float = field(default_factory=time.time)
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass
class DriftReport:
    """A single drift check (feature or model)."""
    kind: str                            # "feature" | "model"
    score: float
    threshold: float
    drifted: bool
    detail: dict[str, Any] = field(default_factory=dict)
    model_version: Optional[int] = None
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


# ── Repository protocol ──────────────────────────────────────────────────────

@runtime_checkable
class PlatformRepo(Protocol):
    # feature store
    def put_feature_snapshot(self, snap: FeatureSnapshot) -> None: ...
    def latest_feature_snapshot(self, entity_id: str) -> Optional[FeatureSnapshot]: ...
    def feature_snapshots(self, since: float = 0.0) -> list[FeatureSnapshot]: ...
    # decision memory
    def add_memory(self, rec: MemoryRecord) -> None: ...
    def get_memory(self, decision_id: str) -> Optional[MemoryRecord]: ...
    def all_memories(self) -> list[MemoryRecord]: ...
    def update_memory_reward(self, decision_id: str, reward: float,
                             outcome: dict[str, Any]) -> None: ...
    # learned params
    def get_param(self, name: str, scope: str) -> Optional[LearnedParam]: ...
    def put_param(self, param: LearnedParam) -> None: ...
    def all_params(self) -> list[LearnedParam]: ...
    # policy
    def get_policy(self, key: str) -> Optional[PolicyState]: ...
    def put_policy(self, state: PolicyState) -> None: ...
    # knowledge graph
    def upsert_edge(self, edge: KGEdge) -> None: ...
    def get_edge(self, source: str, relation: str, target: str) -> Optional[KGEdge]: ...
    def edges_from(self, source: str, relation: Optional[str] = None) -> list[KGEdge]: ...
    def all_edges(self) -> list[KGEdge]: ...
    # learning events (training data)
    def append_event(self, ev: LearningEvent) -> None: ...
    def get_event(self, decision_id: str) -> Optional[LearningEvent]: ...
    def attach_reward(self, decision_id: str, reward: float,
                      outcome: dict[str, Any]) -> None: ...
    def unconsumed_events(self) -> list[LearningEvent]: ...
    def mark_consumed(self, event_ids: list[str]) -> None: ...
    # generic continual-learning state (JSON blobs)
    def get_blob(self, key: str) -> Optional[dict[str, Any]]: ...
    def put_blob(self, key: str, payload: dict[str, Any]) -> None: ...
    # model registry
    def add_model_version(self, mv: "ModelVersion") -> None: ...
    def get_model_version(self, version: int) -> Optional["ModelVersion"]: ...
    def all_model_versions(self) -> list["ModelVersion"]: ...
    def set_active_version(self, version: int) -> None: ...
    def active_version(self) -> Optional[int]: ...
    # evaluation + drift
    def add_evaluation(self, ev: "EvaluationRecord") -> None: ...
    def recent_evaluations(self, limit: int = 20) -> list["EvaluationRecord"]: ...
    def add_drift_report(self, dr: "DriftReport") -> None: ...
    def recent_drift_reports(self, kind: Optional[str] = None,
                             limit: int = 20) -> list["DriftReport"]: ...


# ── In-memory implementation ─────────────────────────────────────────────────

class InMemoryRepo:
    """Dict-backed repository. Deterministic, dependency-free, test-friendly.

    Also a perfectly valid production backend for a single-node deployment when
    paired with periodic ``snapshot()`` / ``restore()`` to disk or Postgres.
    """

    def __init__(self) -> None:
        self._features: dict[str, FeatureSnapshot] = {}
        self._memories: dict[str, MemoryRecord] = {}
        self._params: dict[str, LearnedParam] = {}
        self._policies: dict[str, PolicyState] = {}
        self._edges: dict[str, KGEdge] = {}
        self._events: dict[str, LearningEvent] = {}
        self._blobs: dict[str, dict] = {}
        self._versions: dict[int, ModelVersion] = {}
        self._active_version: Optional[int] = None
        self._evals: list[EvaluationRecord] = []
        self._drifts: list[DriftReport] = []

    # feature store
    def put_feature_snapshot(self, snap: FeatureSnapshot) -> None:
        self._features[snap.id] = snap

    def latest_feature_snapshot(self, entity_id: str) -> Optional[FeatureSnapshot]:
        rows = [s for s in self._features.values() if s.entity_id == entity_id]
        return max(rows, key=lambda s: s.ts) if rows else None

    def feature_snapshots(self, since: float = 0.0) -> list[FeatureSnapshot]:
        return sorted((s for s in self._features.values() if s.ts >= since),
                      key=lambda s: s.ts)

    # decision memory
    def add_memory(self, rec: MemoryRecord) -> None:
        self._memories[rec.decision_id] = rec

    def get_memory(self, decision_id: str) -> Optional[MemoryRecord]:
        return self._memories.get(decision_id)

    def all_memories(self) -> list[MemoryRecord]:
        return list(self._memories.values())

    def update_memory_reward(self, decision_id: str, reward: float,
                             outcome: dict[str, Any]) -> None:
        rec = self._memories.get(decision_id)
        if rec:
            rec.reward = reward
            rec.outcome = outcome

    # learned params
    def get_param(self, name: str, scope: str) -> Optional[LearnedParam]:
        return self._params.get(f"{scope}::{name}")

    def put_param(self, param: LearnedParam) -> None:
        self._params[param.key] = param

    def all_params(self) -> list[LearnedParam]:
        return list(self._params.values())

    # policy
    def get_policy(self, key: str) -> Optional[PolicyState]:
        return self._policies.get(key)

    def put_policy(self, state: PolicyState) -> None:
        self._policies[state.key] = state

    # knowledge graph
    def upsert_edge(self, edge: KGEdge) -> None:
        self._edges[edge.key] = edge

    def get_edge(self, source: str, relation: str, target: str) -> Optional[KGEdge]:
        return self._edges.get(f"{source}|{relation}|{target}")

    def edges_from(self, source: str, relation: Optional[str] = None) -> list[KGEdge]:
        return [e for e in self._edges.values()
                if e.source == source and (relation is None or e.relation == relation)]

    def all_edges(self) -> list[KGEdge]:
        return list(self._edges.values())

    # learning events
    def append_event(self, ev: LearningEvent) -> None:
        self._events[ev.decision_id] = ev

    def get_event(self, decision_id: str) -> Optional[LearningEvent]:
        return self._events.get(decision_id)

    def attach_reward(self, decision_id: str, reward: float,
                      outcome: dict[str, Any]) -> None:
        ev = self._events.get(decision_id)
        if ev:
            ev.reward = reward
            ev.outcome = outcome
            ev.consumed_by_training = False   # re-open for training

    def unconsumed_events(self) -> list[LearningEvent]:
        return [e for e in self._events.values()
                if e.reward is not None and not e.consumed_by_training]

    def mark_consumed(self, event_ids: list[str]) -> None:
        ids = set(event_ids)
        for e in self._events.values():
            if e.id in ids:
                e.consumed_by_training = True

    # continual state blobs
    def get_blob(self, key: str) -> Optional[dict]:
        return self._blobs.get(key)

    def put_blob(self, key: str, payload: dict) -> None:
        self._blobs[key] = payload

    # model registry
    def add_model_version(self, mv: ModelVersion) -> None:
        self._versions[mv.version] = mv

    def get_model_version(self, version: int) -> Optional[ModelVersion]:
        return self._versions.get(version)

    def all_model_versions(self) -> list[ModelVersion]:
        return sorted(self._versions.values(), key=lambda m: m.version)

    def set_active_version(self, version: int) -> None:
        self._active_version = version

    def active_version(self) -> Optional[int]:
        return self._active_version

    # evaluation + drift
    def add_evaluation(self, ev: EvaluationRecord) -> None:
        self._evals.append(ev)

    def recent_evaluations(self, limit: int = 20) -> list[EvaluationRecord]:
        return sorted(self._evals, key=lambda e: e.created_at, reverse=True)[:limit]

    def add_drift_report(self, dr: DriftReport) -> None:
        self._drifts.append(dr)

    def recent_drift_reports(self, kind=None, limit: int = 20) -> list[DriftReport]:
        rows = [d for d in self._drifts if kind is None or d.kind == kind]
        return sorted(rows, key=lambda d: d.created_at, reverse=True)[:limit]

    # persistence helpers (optional single-node durability)
    def snapshot(self) -> dict[str, Any]:
        return {
            "features": [asdict(s) for s in self._features.values()],
            "memories": [asdict(s) for s in self._memories.values()],
            "params": [asdict(s) for s in self._params.values()],
            "policies": [asdict(s) for s in self._policies.values()],
            "edges": [asdict(s) for s in self._edges.values()],
            "events": [asdict(s) for s in self._events.values()],
        }


# ── Small math helpers shared across subsystems ──────────────────────────────

def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
