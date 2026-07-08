"""
resilience/api/routes.py — /api/v1/resilience/* endpoints (additive).

Expose the always-answering recommendation path, the fleet health board, the
chaos harness, recovery orchestration and DR status. The ``/recommend`` endpoint
is designed to never fail: it returns a usable recommendation even if every
intelligent subsystem is down.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/resilience", tags=["resilience"])
_SVC = None


def _svc():
    global _SVC
    if _SVC is None:
        from resilience.service import ResilienceService
        _SVC = ResilienceService()
    return _SVC


class RecommendIn(BaseModel):
    context: dict[str, Any] = Field(default_factory=dict)


@router.post("/recommend")
async def recommend(body: RecommendIn):
    """Always returns a usable recommendation (degrades gracefully, never fails)."""
    try:
        return _svc().recommend(body.context)
    except Exception as exc:  # ultimate safety net
        return {"recommendation": {"action": "irrigate_light_if_dry",
                                   "note": "emergency static default"},
                "source": "emergency", "resilience_level": "none",
                "usable": True, "error": str(exc)}


@router.get("/health")
async def health():
    return _svc().fleet_health()


@router.post("/chaos")
async def chaos():
    return _svc().run_chaos()


@router.post("/recovery/run")
async def recovery():
    return _svc().run_recovery()


@router.get("/dr/status")
async def dr_status():
    return _svc().dr_status()


@router.post("/dr/snapshot")
async def dr_snapshot(label: str = "manual"):
    return _svc().dr_snapshot(label)


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics():
    return _svc().registry.obs.prometheus()
