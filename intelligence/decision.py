"""
intelligence/decision.py — Phases 5–6: Optimization + Decision Engines.

Solves  Decision = argmax_{a ∈ A} U(a | S)  subject to constraints, where
U is a risk-adjusted multi-objective utility:

    U = w_yield·yield + w_profit·profit − w_risk·disease_risk
        − w_water·water − λ·profit_variance − CVaR-style tail penalty

Pipeline: constraint filter → Pareto-dominance filter → weighted utility
ranking → HITL confidence tiering (auto / review / abstain).
"""

from __future__ import annotations

from dataclasses import dataclass

from intelligence.state import SimulatedFuture


@dataclass
class Constraints:
    max_water_litres: float = float("inf")
    max_cost_inr: float = float("inf")


@dataclass
class UtilityWeights:
    yield_w: float = 0.40
    profit_w: float = 0.30
    risk_w: float = 0.15
    water_w: float = 0.10
    variance_penalty: float = 0.05
    tail_penalty: float = 0.10   # weight on P10 downside vs mean


# HITL tiers (mirrors the NEXUS confidence-tier pattern)
AUTO_THRESHOLD = 0.80
REVIEW_THRESHOLD = 0.55


def pareto_front(futures: list[SimulatedFuture]) -> list[SimulatedFuture]:
    """Keep futures not dominated on (yield↑, profit↑, disease_risk↓, water↓)."""
    def dominates(a: SimulatedFuture, b: SimulatedFuture) -> bool:
        ge = (a.yield_frac_mean >= b.yield_frac_mean and
              a.profit_index_mean >= b.profit_index_mean and
              a.disease_risk <= b.disease_risk and
              a.water_used_l <= b.water_used_l)
        gt = (a.yield_frac_mean > b.yield_frac_mean or
              a.profit_index_mean > b.profit_index_mean or
              a.disease_risk < b.disease_risk or
              a.water_used_l < b.water_used_l)
        return ge and gt
    return [f for f in futures
            if not any(dominates(g, f) for g in futures if g is not f)]


def utility(f: SimulatedFuture, w: UtilityWeights,
            water_scale_l: float) -> float:
    """Risk-adjusted scalar utility. All terms normalized to ~[0,1] ranges."""
    water_norm = f.water_used_l / max(water_scale_l, 1.0)
    profit_norm = f.profit_index_mean / 100.0
    downside = max(0.0, f.yield_frac_mean - f.yield_frac_p10)
    return round(
        w.yield_w * f.yield_frac_mean
        + w.profit_w * profit_norm
        - w.risk_w * f.disease_risk
        - w.water_w * water_norm
        - w.variance_penalty * (f.profit_index_sigma / 100.0)
        - w.tail_penalty * downside, 5)


def rank(futures: list[SimulatedFuture], *,
         constraints: Constraints | None = None,
         weights: UtilityWeights | None = None,
         land_acres: float = 1.0) -> list[dict]:
    """Constraint-filter, Pareto-filter, then rank by utility (desc).

    Water is normalized against the 80mm-application sanity ceiling for this
    farm (physically meaningful, farm-size invariant) — NOT against the
    candidate max, which made the largest irrigation absorb the full water
    penalty regardless of actual volume (V20-rc bug #2).
    """
    from intelligence.physics import LITRES_PER_MM_PER_ACRE
    c = constraints or Constraints()
    w = weights or UtilityWeights()
    feasible = [f for f in futures
                if f.water_used_l <= c.max_water_litres
                and f.action.cost_inr <= c.max_cost_inr]
    infeasible = [f for f in futures if f not in feasible]
    front = pareto_front(feasible) if feasible else []
    water_scale = 80.0 * LITRES_PER_MM_PER_ACRE * max(land_acres, 0.1)
    rows = []
    for f in feasible:
        rows.append({
            "action": f.action.key,
            "label": f.action.label,
            "utility": utility(f, w, water_scale),
            "yield_mean": f.yield_frac_mean,
            "yield_p10": f.yield_frac_p10,
            "yield_p90": f.yield_frac_p90,
            "disease_risk": f.disease_risk,
            "water_litres": f.water_used_l,
            "profit_index": f.profit_index_mean,
            "profit_sigma": f.profit_index_sigma,
            "pareto_optimal": f in front,
            "feasible": True,
        })
    for f in infeasible:
        rows.append({"action": f.action.key, "label": f.action.label,
                     "utility": None, "feasible": False,
                     "reason": "violates water/cost constraint"})
    rows.sort(key=lambda r: (r["feasible"], r["utility"] or -1e9), reverse=True)
    return rows


def decision_confidence(ranking: list[dict], state_confidence: float) -> float:
    """
    Combine (a) upstream state-estimation confidence with (b) a regret-aware
    margin bonus. Key property: near-equal utilities between top actions mean
    LOW REGRET (either choice is fine), so the margin component has a floor
    of 0.6 rather than collapsing to zero — abstaining between two good
    options would be a false alarm (V20-rc bug #4).
    """
    feasible = [r for r in ranking if r.get("feasible")]
    if not feasible:
        return 0.0
    if len(feasible) == 1:
        margin_score = 0.7
    else:
        margin = (feasible[0]["utility"] or 0) - (feasible[1]["utility"] or 0)
        margin_score = 0.6 + 0.4 * min(1.0, margin / 0.03)
    return round(max(0.0, min(0.99, 0.55 * state_confidence + 0.45 * margin_score)), 3)


def tier(confidence: float) -> str:
    if confidence >= AUTO_THRESHOLD:
        return "auto"
    if confidence >= REVIEW_THRESHOLD:
        return "review"
    return "abstain"
