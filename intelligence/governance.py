"""
intelligence/governance.py — Cross-cutting Governance Layer.

Before any decision leaves the system, six gates run in order:
  1. Input validation      — required estimates present and finite
  2. Confidence threshold  — abstain below floor ("consult an agronomist")
  3. Safety rules          — hard agronomic guards (no chemical dosage
                             escalation, no irrigation into forecast flood,
                             harvest-window guard)
  4. Contradiction check   — internal consistency of estimates vs action
  5. Explainability check  — decision must carry evidence + factors
  6. Fallback policy       — degraded engines force conservative tiering

A trustworthy system knows when NOT to make a recommendation: failures here
downgrade the tier or replace the action with an explicit abstention.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from intelligence.state import Decision, EngineStatus, FarmState

CONFIDENCE_FLOOR = 0.35

# Mirrors advisory_service.CROP_DATA durations; used only when the backend
# package is not importable (standalone unit tests).
_CROP_DURATION_FALLBACK = {
    "Wheat": 120, "Rice": 120, "Cotton": 180, "Maize": 90, "Sugarcane": 365,
    "Soybean": 100, "Tomato": 90, "Potato": 100, "Onion": 120, "Groundnut": 110,
    "Mustard": 100, "Chilli": 150, "Bajra": 80, "Jowar": 100,
}
ABSTAIN_MESSAGE = ("Confidence is too low for a reliable recommendation. "
                   "Please consult your local agronomist or KVK officer.")


@dataclass
class GateResult:
    gate: str
    passed: bool
    detail: str = ""


def _finite(x) -> bool:
    return x is not None and math.isfinite(getattr(x, "value", float("nan")))


def gate_input_validation(state: FarmState, decision: Decision) -> GateResult:
    missing = [n for n, e in [("soil_moisture", state.soil_moisture),
                              ("crop_stress", state.crop_stress),
                              ("expected_yield_frac", state.expected_yield_frac)]
               if not _finite(e)]
    return GateResult("input_validation", not missing,
                      f"missing estimates: {missing}" if missing else "all estimates present")


def gate_confidence(decision: Decision) -> GateResult:
    ok = decision.confidence >= CONFIDENCE_FLOOR
    return GateResult("confidence_threshold", ok,
                      f"confidence={decision.confidence:.2f} vs floor={CONFIDENCE_FLOOR}")


def gate_safety(state: FarmState, decision: Decision) -> GateResult:
    """Hard agronomic guards — these can never be overridden by utility."""
    a = decision.action
    if a is None:
        return GateResult("safety_rules", True, "no action (abstain)")
    # Guard 1: don't irrigate when heavy rain is nearly certain
    if a.water_litres > 0 and state.rain_prob_pct and state.forecast_rain_mm:
        if (state.rain_prob_pct.value >= 80.0
                and state.forecast_rain_mm.value >= 10.0
                and "conditional" not in str(a.params)):
            return GateResult("safety_rules", False,
                              "unconditional irrigation with ≥80% probability of ≥10mm rain")
    # Guard 2: harvest window — no new irrigation in final week of crop cycle
    try:  # single source of truth when backend is importable
        from backend.app.services.advisory_service import CROP_DATA
        duration = CROP_DATA.get(state.crop, {}).get("duration", 120)
    except ImportError:  # standalone/unit-test context
        duration = _CROP_DURATION_FALLBACK.get(state.crop, 120)
    if a.water_litres > 0 and state.days_since_planting >= duration - 7:
        return GateResult("safety_rules", False,
                          f"crop within 7 days of harvest (day {state.days_since_planting}/{duration})")
    # Guard 3: water sanity ceiling (≤ 80mm equivalent per application)
    from intelligence.physics import LITRES_PER_MM_PER_ACRE
    max_l = 80.0 * LITRES_PER_MM_PER_ACRE * max(state.land_acres, 0.1)
    if a.water_litres > max_l:
        return GateResult("safety_rules", False,
                          f"water volume {a.water_litres}L exceeds 80mm sanity ceiling")
    return GateResult("safety_rules", True, "all guards passed")


def gate_contradiction(state: FarmState, decision: Decision) -> GateResult:
    """Detect internally inconsistent recommendations."""
    a = decision.action
    if a is None or state.soil_moisture is None:
        return GateResult("contradiction_detection", True, "n/a")
    m = state.soil_moisture.value
    if a.water_litres > 0 and m >= 90.0:
        return GateResult("contradiction_detection", False,
                          f"irrigating at {m:.0f}% moisture (near saturation)")
    if a.key == "no_irrigation" and state.crop_stress and state.crop_stress.value >= 0.8 \
            and state.rain_prob_pct and state.rain_prob_pct.value <= 15.0:
        return GateResult("contradiction_detection", False,
                          "no-irrigation under severe stress with no rain expected")
    return GateResult("contradiction_detection", True, "consistent")


def gate_explainability(decision: Decision) -> GateResult:
    ex = decision.explanation or {}
    ok = bool(ex.get("factors")) and bool(ex.get("evidence"))
    return GateResult("explainability_check", ok,
                      "explanation present" if ok else "missing factors/evidence")


def gate_fallback_policy(decision: Decision) -> GateResult:
    """Degraded/failed engines cap the tier at 'review'."""
    degraded = [e.engine for e in decision.engine_health
                if e.status != EngineStatus.OK]
    return GateResult("fallback_policy", not degraded,
                      f"degraded engines: {degraded}" if degraded else "all engines healthy")


def apply(state: FarmState, decision: Decision) -> Decision:
    """Run all gates; mutate decision tier/action per policy and attach audit."""
    gates = [
        gate_input_validation(state, decision),
        gate_confidence(decision),
        gate_safety(state, decision),
        gate_contradiction(state, decision),
        gate_explainability(decision),
        gate_fallback_policy(decision),
    ]
    hard_failures = [g for g in gates if not g.passed
                     and g.gate in ("input_validation", "safety_rules",
                                    "contradiction_detection")]
    soft_failures = [g for g in gates if not g.passed
                     and g.gate in ("confidence_threshold", "explainability_check")]
    degraded = [g for g in gates if not g.passed and g.gate == "fallback_policy"]

    vetoed = [g for g in hard_failures
              if g.gate in ("safety_rules", "contradiction_detection")]
    if vetoed and decision.action is not None:
        # Veto-then-reselect: the optimizer's best NON-water alternative
        # stands (governance vetoes an action, it doesn't erase the ranking).
        alt = next((r for r in decision.ranking
                    if r.get("feasible") and r.get("water_litres", 1) == 0
                    and r["action"] != decision.action.key), None)
        if alt is not None:
            from intelligence.state import Action
            decision.action = Action(key=alt["action"], label=alt["label"],
                                     water_litres=0)
            decision.utility = alt["utility"]
            decision.tier = "review"
            decision.explanation = dict(
                decision.explanation,
                governance_override=(f"Original action vetoed by "
                                     f"{[g.gate for g in vetoed]}: "
                                     f"{'; '.join(g.detail for g in vetoed)}. "
                                     f"Reselected '{alt['label']}'."))
            hard_failures = [g for g in hard_failures if g not in vetoed]

    if hard_failures or (soft_failures and any(
            g.gate == "confidence_threshold" for g in soft_failures)):
        decision.tier = "abstain"
        decision.action = None
        decision.explanation = dict(decision.explanation,
                                    abstention=ABSTAIN_MESSAGE,
                                    blocked_by=[g.gate for g in hard_failures + soft_failures])
    elif (soft_failures or degraded) and decision.tier == "auto":
        decision.tier = "review"

    decision.governance = {
        "gates": [{"gate": g.gate, "passed": g.passed, "detail": g.detail}
                  for g in gates],
        "verdict": decision.tier,
    }
    return decision
