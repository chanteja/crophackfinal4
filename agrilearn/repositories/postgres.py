"""
agrilearn/repositories/postgres.py — durability bridge for the warm in-memory repo.

The learners are synchronous and latency-sensitive at serve time, while the app
is async. Rather than force async into the hot path, we run a *warm
InMemoryRepo* as the online store and use this module to (a) hydrate it from
Postgres on startup and (b) flush mutated learner state back for durability and
cross-worker sharing. Per-decision writes (memory / event / snapshot) are also
mirrored so no training data is lost if the process restarts.

This is deliberately simple and correct; at higher scale the same interface is
satisfied by a Redis-backed shared cache + pgvector for k-NN, with no change to
any learner. Every function is best-effort and never raises into the request.
"""

from __future__ import annotations

import logging
import uuid as uuidlib
from typing import Any

from agrilearn.repositories.base import (
    InMemoryRepo, KGEdge, LearnedParam, LearningEvent, MemoryRecord, ModelVersion,
    PolicyState,
)

logger = logging.getLogger("agrilearn.repositories.postgres")


def _uuid(x: str):
    try:
        return uuidlib.UUID(str(x))
    except Exception:
        return uuidlib.uuid4()


async def hydrate(repo: InMemoryRepo, session) -> dict[str, int]:
    """Load durable learner state (params, policy, KG, memory) into ``repo``."""
    from sqlalchemy import select
    from backend.app.models.models import (
        DecisionMemory, KGEdgeRow, LearnedParameter, LearningEventRow, PolicyStateRow,
    )
    counts = {"params": 0, "policy": 0, "edges": 0, "memory": 0, "events": 0}

    for row in (await session.execute(select(LearnedParameter))).scalars():
        repo.put_param(LearnedParam(name=row.name, scope=row.scope, value=row.value,
                                    n_observations=row.n_observations or 0,
                                    version=row.version or 1))
        counts["params"] += 1
    for row in (await session.execute(select(PolicyStateRow))).scalars():
        repo.put_policy(PolicyState(key=row.key, payload=row.payload or {},
                                    n_updates=row.n_updates or 0))
        counts["policy"] += 1
    for row in (await session.execute(select(KGEdgeRow))).scalars():
        repo.upsert_edge(KGEdge(source=row.source, relation=row.relation,
                                target=row.target, weight=row.weight or 0.0,
                                n_observations=row.n_observations or 0,
                                context=row.context or {}))
        counts["edges"] += 1
    for row in (await session.execute(select(DecisionMemory))).scalars():
        repo.add_memory(MemoryRecord(decision_id=str(row.decision_id),
                                     embedding=row.embedding or [],
                                     context=row.context or {},
                                     action_key=row.action_key,
                                     reward=row.reward, outcome=row.outcome or {}))
        counts["memory"] += 1
    for row in (await session.execute(select(LearningEventRow))).scalars():
        repo.append_event(LearningEvent(decision_id=str(row.decision_id),
                                        context=row.context or {},
                                        action_key=row.action_key,
                                        predicted=row.predicted or {},
                                        reward=row.reward, outcome=row.outcome or {},
                                        consumed_by_training=bool(row.consumed_by_training)))
        counts["events"] += 1
    # V22: continual-learning state (blobs, model registry)
    try:
        from backend.app.models.models import ContinualState, ModelVersionRow
        for row in (await session.execute(select(ContinualState))).scalars():
            repo.put_blob(row.key, row.payload or {})
            counts["blobs"] = counts.get("blobs", 0) + 1
        for row in (await session.execute(select(ModelVersionRow))).scalars():
            repo.add_model_version(ModelVersion(
                version=row.version, status=row.status, artifact=row.artifact or {},
                metrics=row.metrics or {}, parent=row.parent, notes=row.notes or ""))
            if row.status == "active":
                repo.set_active_version(row.version)
            counts["versions"] = counts.get("versions", 0) + 1
    except Exception as exc:  # pragma: no cover
        logger.warning("continual hydrate skipped: %s", exc)
    logger.info("agrilearn hydrate: %s", counts)
    return counts


async def flush(repo: InMemoryRepo, session) -> None:
    """Upsert mutated learner state back to Postgres (best-effort, idempotent)."""
    from sqlalchemy.dialects.postgresql import insert
    from backend.app.models.models import (
        DecisionMemory, KGEdgeRow, LearnedParameter, LearningEventRow, PolicyStateRow,
    )

    async def _upsert(table, rows, index_elements, update_cols):
        if not rows:
            return
        stmt = insert(table).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=index_elements,
            set_={c: getattr(stmt.excluded, c) for c in update_cols})
        await session.execute(stmt)

    await _upsert(LearnedParameter,
                  [{"id": uuidlib.uuid4(), "name": p.name, "scope": p.scope,
                    "value": p.value, "n_observations": p.n_observations,
                    "version": p.version} for p in repo.all_params()],
                  ["name", "scope"], ["value", "n_observations", "version"])
    await _upsert(PolicyStateRow,
                  [{"id": uuidlib.uuid4(), "key": s.key, "payload": s.payload,
                    "n_updates": s.n_updates}
                   for s in [repo.get_policy(k) for k in list(repo._policies)]],
                  ["key"], ["payload", "n_updates"])
    await _upsert(KGEdgeRow,
                  [{"id": uuidlib.uuid4(), "source": e.source, "relation": e.relation,
                    "target": e.target, "weight": e.weight,
                    "n_observations": e.n_observations, "context": e.context}
                   for e in repo.all_edges()],
                  ["source", "relation", "target"],
                  ["weight", "n_observations", "context"])
    await _upsert(DecisionMemory,
                  [{"id": uuidlib.uuid4(), "decision_id": _uuid(m.decision_id),
                    "embedding": m.embedding, "context": m.context,
                    "action_key": m.action_key, "reward": m.reward,
                    "outcome": m.outcome} for m in repo.all_memories()],
                  ["decision_id"], ["reward", "outcome", "action_key"])
    await _upsert(LearningEventRow,
                  [{"id": uuidlib.uuid4(), "decision_id": _uuid(e.decision_id),
                    "context": e.context, "action_key": e.action_key,
                    "predicted": e.predicted, "reward": e.reward,
                    "outcome": e.outcome,
                    "consumed_by_training": e.consumed_by_training}
                   for e in list(repo._events.values())],
                  ["decision_id"],
                  ["reward", "outcome", "consumed_by_training"])

    # V22: continual-learning state
    try:
        from backend.app.models.models import (
            ContinualState, DriftReportRow, EvaluationRecordRow, ModelVersionRow,
        )
        await _upsert(ContinualState,
                      [{"id": uuidlib.uuid4(), "key": k, "payload": repo.get_blob(k)}
                       for k in list(getattr(repo, "_blobs", {}))],
                      ["key"], ["payload"])
        await _upsert(ModelVersionRow,
                      [{"id": uuidlib.uuid4(), "version": m.version, "status": m.status,
                        "artifact": m.artifact, "metrics": m.metrics,
                        "parent": m.parent, "notes": m.notes}
                       for m in repo.all_model_versions()],
                      ["version"], ["status", "artifact", "metrics", "parent", "notes"])
        for ev in getattr(repo, "_evals", []):
            session.add(EvaluationRecordRow(id=uuidlib.uuid4(), metrics=ev.metrics,
                                            model_version=ev.model_version, n=ev.n))
        for dr in getattr(repo, "_drifts", []):
            session.add(DriftReportRow(id=uuidlib.uuid4(), kind=dr.kind, score=dr.score,
                                       threshold=dr.threshold, drifted=dr.drifted,
                                       detail=dr.detail, model_version=dr.model_version))
        repo._evals = []  # flushed → clear the append buffers
        repo._drifts = []
    except Exception as exc:  # pragma: no cover
        logger.warning("continual flush skipped: %s", exc)

    await session.commit()
