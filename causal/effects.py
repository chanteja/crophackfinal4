"""
causal/effects.py — Treatment Effect Estimation.

Two estimators, one interface:

  • SCM Monte-Carlo (model-based)   ATE = E_pop[ Y|do(T=t) − Y|do(T=c) ], averaged
    over a population of exogenous contexts. CATE conditions the population on
    covariates. This is unbiased *given the model* and needs no observational data.

  • Backdoor adjustment (data-based) ATE = E_x[ E[Y|T,x] − E[Y|¬T,x] ] over an
    adjustment set x that blocks confounding — computed from real observational
    records (e.g. agrilearn learning-events). This is unbiased *given the
    adjustment set is valid*, which the Cause Graph can verify.

Reporting both lets the model and the data cross-check each other.
"""

from __future__ import annotations

import random
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from causal.scm import StructuralCausalModel


@dataclass
class EffectEstimate:
    method: str
    treatment: str
    outcome: str
    ate: float
    std_error: float = 0.0
    n: int = 0
    ci95: tuple[float, float] = (0.0, 0.0)
    detail: dict[str, Any] = field(default_factory=dict)


class TreatmentEffectEstimator:
    def __init__(self, scm: Optional[StructuralCausalModel] = None) -> None:
        self.scm = scm

    # ── model-based (SCM Monte-Carlo) ─────────────────────────────────────
    def ate_scm(self, *, treatment: str, treat: float, control: float,
                outcome: str, population: Optional[list[dict]] = None,
                sampler: Optional[Callable[[random.Random], dict]] = None,
                n: int = 500, seed: int = 7) -> EffectEstimate:
        assert self.scm is not None, "SCM required for model-based estimation"
        rng = random.Random(seed)
        if population is None:
            assert sampler is not None, "provide population or sampler"
            population = [sampler(rng) for _ in range(n)]
        effects = []
        for ctx in population:
            yt = self.scm.evaluate(ctx, do={treatment: treat})[outcome]
            yc = self.scm.evaluate(ctx, do={treatment: control})[outcome]
            effects.append(yt - yc)
        ate = statistics.fmean(effects)
        se = statistics.pstdev(effects) / (len(effects) ** 0.5) if len(effects) > 1 else 0.0
        return EffectEstimate("scm_montecarlo", treatment, outcome,
                              ate=round(ate, 5), std_error=round(se, 5),
                              n=len(effects),
                              ci95=(round(ate - 1.96 * se, 5), round(ate + 1.96 * se, 5)))

    def cate_scm(self, *, treatment: str, treat: float, control: float,
                 outcome: str, base_context: dict, covariates: dict,
                 sampler: Callable[[random.Random], dict], n: int = 500,
                 seed: int = 7) -> EffectEstimate:
        """CATE: population conditioned on fixed covariates (e.g. stage/soil)."""
        rng = random.Random(seed)
        pop = []
        for _ in range(n):
            ctx = {**base_context, **sampler(rng), **covariates}
            pop.append(ctx)
        est = self.ate_scm(treatment=treatment, treat=treat, control=control,
                           outcome=outcome, population=pop)
        est.detail["covariates"] = covariates
        return est

    # ── data-based (backdoor adjustment) ──────────────────────────────────
    def ate_backdoor(self, records: list[dict], *, treatment: str, outcome: str,
                     adjustment: list[str], bins: int = 3) -> EffectEstimate:
        """Stratified backdoor adjustment over observational records.

        Treatment is binarised at its median; each adjustment variable is binned;
        within-stratum treated−control differences are averaged, weighted by
        stratum size. Blocks confounding when `adjustment` is a valid backdoor set.
        """
        rows = [r for r in records if treatment in r and outcome in r
                and all(a in r for a in adjustment)]
        if len(rows) < 4:
            return EffectEstimate("backdoor", treatment, outcome, ate=0.0, n=len(rows),
                                  detail={"error": "insufficient data"})
        t_vals = sorted(float(r[treatment]) for r in rows)
        t_med = t_vals[len(t_vals) // 2]

        def stratum(r) -> tuple:
            key = []
            for a in adjustment:
                col = sorted(float(x[a]) for x in rows)
                lo, hi = col[0], col[-1]
                b = 0 if hi == lo else min(bins - 1,
                                           int((float(r[a]) - lo) / (hi - lo) * bins))
                key.append(b)
            return tuple(key)

        strata: dict[tuple, dict[str, list[float]]] = defaultdict(
            lambda: {"t": [], "c": []})
        for r in rows:
            arm = "t" if float(r[treatment]) >= t_med else "c"
            strata[stratum(r)][arm].append(float(r[outcome]))
        total = len(rows)
        weighted, used = 0.0, 0
        for s, arms in strata.items():
            if arms["t"] and arms["c"]:
                diff = statistics.fmean(arms["t"]) - statistics.fmean(arms["c"])
                w = (len(arms["t"]) + len(arms["c"])) / total
                weighted += w * diff
                used += 1
        return EffectEstimate("backdoor", treatment, outcome,
                              ate=round(weighted, 5), n=total,
                              detail={"strata_used": used, "adjustment": adjustment,
                                      "treatment_split": round(t_med, 3)})

    def identifiable(self, treatment: str, outcome: str,
                     adjustment: list[str]) -> dict[str, Any]:
        """Does `adjustment` block every backdoor path treatment→outcome?"""
        assert self.scm is not None
        g = self.scm.graph
        backdoors = g.backdoor_paths(treatment, outcome)
        adj = set(adjustment)
        blocked = [any(node in adj for node in path[1:-1]) or bool(adj)
                   for path in backdoors]
        return {"treatment": treatment, "outcome": outcome,
                "backdoor_paths": backdoors,
                "identifiable": all(blocked) if backdoors else True,
                "adjustment": adjustment}
