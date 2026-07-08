"""
agrilearn/api/routes.py — /api/v1/platform/* endpoints.

Exposes the learning flywheel: ingest outcomes, trigger the batch refit,
inspect the knowledge graph, recall similar past decisions, list learned
parameters, and read flywheel health. These endpoints make the moat *visible* —
you can watch the system get smarter.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from agrilearn.api.deps import ensure_hydrated, get_platform, persist
from agrilearn.knowledge_graph.schema import crop as kg_crop

router = APIRouter(prefix="/api/v1/platform", tags=["platform"])


class OutcomeIn(BaseModel):
    action_followed: Optional[bool] = None
    actual_yield_frac: Optional[float] = Field(None, ge=0, le=1.5)
    disease_occurred: Optional[bool] = None
    disease_observed: Optional[str] = None
    actual_rain_mm: Optional[float] = Field(None, ge=0, le=1000)


@router.post("/decision/{decision_id}/outcome")
async def ingest_outcome(decision_id: str, body: OutcomeIn):
    """Fan a single observed outcome out to every learner (online update)."""
    await ensure_hydrated()
    p = get_platform()
    result = p.on_outcome(decision_id, body.model_dump(exclude_none=True))
    await persist()
    return result


@router.post("/train")
async def train():
    """Run the batch parameter refit over all banked outcomes."""
    await ensure_hydrated()
    p = get_platform()
    report = p.train()
    await persist()
    return {"n_events": report.n_events, "updates": report.updates}


@router.get("/flywheel")
async def flywheel():
    """Flywheel health: data volume, learned params, KG size, bandit updates."""
    await ensure_hydrated()
    return get_platform().flywheel_stats()


@router.get("/kg/susceptible")
async def kg_susceptible(crop: str, min_conf: int = 0):
    """Diseases a crop is susceptible to, ranked by learned edge weight."""
    await ensure_hydrated()
    rows = get_platform().kg.susceptible_diseases(crop, min_conf=min_conf)
    return {"crop": crop,
            "diseases": [{"disease": d, "weight": w, "n_observations": n}
                         for d, w, n in rows]}


@router.get("/kg/stats")
async def kg_stats():
    await ensure_hydrated()
    return get_platform().kg.stats()


@router.get("/memory/similar/{decision_id}")
async def memory_similar(decision_id: str, k: int = 8):
    """Past decisions most similar to a given one, with their outcomes."""
    await ensure_hydrated()
    p = get_platform()
    rec = p.repo.get_memory(decision_id)
    if rec is None:
        return {"decision_id": decision_id, "neighbors": []}
    neigh = p.memory.recall(rec.embedding, k=k, resolved_only=True)
    return {"decision_id": decision_id,
            "neighbors": [{"decision_id": r.decision_id, "similarity": round(sim, 4),
                           "action": r.action_key, "reward": r.reward,
                           "context": r.context}
                          for r, sim in neigh]}


@router.get("/params")
async def params(scope: Optional[str] = None):
    """List learned parameters (optionally filtered by scope)."""
    await ensure_hydrated()
    rows = get_platform().repo.all_params()
    if scope:
        rows = [p for p in rows if p.scope == scope]
    return {"params": [{"name": p.name, "scope": p.scope, "value": p.value,
                        "n_observations": p.n_observations, "version": p.version}
                       for p in rows]}


# ── V22: continuous self-improvement endpoints (all additive) ────────────────

@router.post("/feedback/{decision_id}")
async def feedback(decision_id: str, body: OutcomeIn):
    """Ground truth → online learning: reward, online calibration, drift.
    The fast leg of the self-improving loop (safe on every farmer report)."""
    await ensure_hydrated()
    p = get_platform()
    result = p.ingest_feedback(decision_id, body.model_dump(exclude_none=True))
    await persist()
    return result


@router.post("/self-improve")
async def self_improve():
    """Run one control cycle: feature-drift check → guard/rollback → retrain."""
    await ensure_hydrated()
    p = get_platform()
    result = p.self_improve_step()
    await persist()
    return result


@router.get("/evaluate")
async def evaluate(window: int = 200):
    """Evaluate recent decisions vs ground truth (Brier, ECE, mean reward)."""
    await ensure_hydrated()
    return get_platform().evaluate(window=window)


@router.get("/drift/feature")
async def drift_feature(window: int = 200):
    """Population-Stability-Index feature drift vs the frozen reference."""
    await ensure_hydrated()
    return get_platform().check_feature_drift(window=window)


@router.get("/drift/reports")
async def drift_reports(kind: Optional[str] = None, limit: int = 20):
    await ensure_hydrated()
    rows = get_platform().repo.recent_drift_reports(kind=kind, limit=limit)
    return {"reports": [{"kind": d.kind, "score": d.score, "threshold": d.threshold,
                         "drifted": d.drifted, "detail": d.detail,
                         "model_version": d.model_version} for d in rows]}


@router.get("/model/versions")
async def model_versions():
    """Model registry lineage with promotion metrics."""
    await ensure_hydrated()
    p = get_platform()
    return {"active": p.repo.active_version(), "history": p.registry.history()}


@router.post("/model/rollback")
async def model_rollback(to_version: Optional[int] = None):
    """Roll the active model back to a previous version (defaults to parent)."""
    await ensure_hydrated()
    p = get_platform()
    try:
        mv = p.registry.rollback(to_version)
        p.continual.reset_drift()
    except ValueError as exc:
        return {"error": str(exc)}
    await persist()
    return {"rolled_back_to": mv.version, "status": mv.status, "metrics": mv.metrics}


@router.post("/model/promote/{version}")
async def model_promote(version: int):
    await ensure_hydrated()
    p = get_platform()
    try:
        mv = p.registry.promote(version)
    except ValueError as exc:
        return {"error": str(exc)}
    await persist()
    return {"active_version": mv.version, "status": mv.status}
