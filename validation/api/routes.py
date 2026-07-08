"""
validation/api/routes.py — /api/v1/validation/* endpoints (additive).

Run benchmarks, evaluate arbitrary predictions, analyse field trials, and fetch
auto-generated reports/dashboards. Everything is reproducible (seeded datasets)
and returns machine-readable metrics.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from validation.dashboard import html_dashboard
from validation.datasets import BENCHMARKS
from validation.evaluation import EvaluationEngine
from validation.field_trial import FieldTrial
from validation.report import markdown_report
from validation.service import ValidationService

router = APIRouter(prefix="/api/v1/validation", tags=["validation"])


@router.get("/benchmarks")
async def benchmarks():
    return {"benchmarks": list(BENCHMARKS.keys())}


class EvaluateIn(BaseModel):
    task: str                              # classification | regression | calibration
    y_true: list[Any]
    y_pred: list[Any] = Field(default_factory=list)
    probs: Optional[list[float]] = None
    labels: Optional[list[Any]] = None


@router.post("/evaluate")
async def evaluate(body: EvaluateIn):
    return EvaluationEngine().evaluate(body.y_true, body.y_pred, body.task,
                                       probs=body.probs, labels=body.labels)


class PlotIn(BaseModel):
    arm: str
    yield_frac: Optional[float] = None
    water_litres: Optional[float] = None
    revenue: Optional[float] = None
    cost: Optional[float] = None


class TrialIn(BaseModel):
    name: str = "trial"
    plots: list[PlotIn]


@router.post("/field-trial")
async def field_trial(body: TrialIn):
    ft = FieldTrial(body.name)
    for p in body.plots:
        ft.enroll(f"p{len(ft.plots)}", arm=p.arm, yield_frac=p.yield_frac,
                  water_litres=p.water_litres, revenue=p.revenue, cost=p.cost)
    return ft.analyze()


@router.post("/run")
async def run(trial: bool = True):
    """Run the full auto-validation (benchmarks + trial) → results bundle."""
    svc = ValidationService()
    evals = svc.run_benchmarks()
    bundle: dict[str, Any] = {"evaluations": evals}
    if trial:
        bundle["trial"] = svc.simulate_field_trial()
    return bundle


@router.post("/report")
async def report(body: dict[str, Any]):
    return {"markdown": markdown_report(body)}


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard():
    svc = ValidationService()
    bundle = {"evaluations": svc.run_benchmarks(), "trial": svc.simulate_field_trial()}
    return HTMLResponse(html_dashboard(bundle))
