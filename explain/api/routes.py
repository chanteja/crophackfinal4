"""
explain/api/routes.py — /api/v1/explain/* endpoints (additive; nothing removed).

Produce, fetch, render and validate explanations through the stable contract.
Because everything goes through the schema, these endpoints don't change when the
underlying recommendation model is replaced.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from explain.service import ExplanationService

router = APIRouter(prefix="/api/v1/explain", tags=["explainability"])
_SVC: Optional[ExplanationService] = None


def _svc() -> ExplanationService:
    global _SVC
    if _SVC is None:
        _SVC = ExplanationService()
    return _SVC


class ExplainIn(BaseModel):
    model_kind: str = Field("generic", description="decision|causal|agents|generic")
    model_output: dict[str, Any]
    model_name: Optional[str] = None
    decision_id: Optional[str] = None


@router.get("/schema")
async def schema():
    return _svc().schema_info()


@router.post("/explain")
async def explain(body: ExplainIn):
    kw: dict[str, Any] = {}
    if body.model_name:
        kw["model_name"] = body.model_name
    if body.decision_id:
        kw["decision_id"] = body.decision_id
    try:
        exp = _svc().explain(body.model_output, model_kind=body.model_kind, **kw)
    except ValueError as exc:
        return {"error": str(exc)}
    return exp.to_dict()


@router.post("/validate")
async def validate(body: dict[str, Any]):
    errors = _svc().validate(body)
    return {"valid": not errors, "errors": errors}


@router.get("/explanation/{explanation_id}")
async def get_explanation(explanation_id: str):
    exp = _svc().get(explanation_id)
    return exp.to_dict() if exp else {"explanation_id": explanation_id, "found": False}


@router.get("/explanation/{explanation_id}/render")
async def render_explanation(explanation_id: str, format: str = "md"):
    out = _svc().render(explanation_id, fmt=format)
    if out is None:
        return {"explanation_id": explanation_id, "found": False}
    if format == "html":
        return HTMLResponse(out)
    return {"markdown": out}
