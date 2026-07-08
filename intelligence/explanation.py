"""
intelligence/explanation.py — Phase 7: Explanation Engine.

Every recommendation must answer "why?" with evidence, confidence, and
factor attributions — a leave-one-out utility sensitivity per objective
(SHAP-style additive attribution over the utility terms, exact for a
linear utility so no approximation error).

Output is structured for programmatic use AND rendered into farmer-facing
plain language (translation_service handles Indic languages downstream).
"""

from __future__ import annotations

from intelligence.decision import UtilityWeights
from intelligence.state import Decision, FarmState, SimulatedFuture


def factor_attribution(f: SimulatedFuture, w: UtilityWeights,
                       water_scale_l: float) -> list[dict]:
    """Exact additive contribution of each utility term for the chosen future."""
    water_norm = f.water_used_l / max(water_scale_l, 1.0)
    downside = max(0.0, f.yield_frac_mean - f.yield_frac_p10)
    terms = [
        ("expected_yield", w.yield_w * f.yield_frac_mean,
         f"Expected yield {f.yield_frac_mean * 100:.0f}% of potential "
         f"(P10–P90: {f.yield_frac_p10 * 100:.0f}–{f.yield_frac_p90 * 100:.0f}%)"),
        ("profit", w.profit_w * f.profit_index_mean / 100.0,
         f"Profit index {f.profit_index_mean:.1f} ± {f.profit_index_sigma:.1f}"),
        ("disease_risk", -w.risk_w * f.disease_risk,
         f"Disease risk {f.disease_risk * 100:.0f}% over next 7 days"),
        ("water_cost", -w.water_w * water_norm,
         f"Water use {f.water_used_l:,.0f} L"),
        ("outcome_variance", -w.variance_penalty * f.profit_index_sigma / 100.0,
         "Penalty for uncertain profit outcomes"),
        ("downside_tail", -w.tail_penalty * downside,
         "Penalty for worst-case (P10) yield shortfall"),
    ]
    return [{"factor": k, "contribution": round(v, 4), "detail": d}
            for k, v, d in sorted(terms, key=lambda t: -abs(t[1]))]


def build(state: FarmState, decision: Decision, chosen: SimulatedFuture | None,
          alternatives: list[SimulatedFuture], w: UtilityWeights) -> dict:
    """Assemble the full explanation object attached to every Decision."""
    evidence: list[str] = []
    for name, est in [("soil_moisture", state.soil_moisture),
                      ("water_deficit", state.water_deficit),
                      ("crop_stress", state.crop_stress),
                      ("rain_probability", state.rain_prob_pct),
                      ("expected_yield", state.expected_yield_frac)]:
        if est is not None:
            evidence.append(f"{name}={est.value:.1f}±{est.sigma:.1f} "
                            f"(conf {est.confidence:.0%}; {'; '.join(est.evidence[:2])})")
    if state.disease.probs:
        top, p = state.disease.top
        evidence.append(f"disease_belief: {top}={p:.0%}, "
                        f"unknown={state.disease.unknown_mass:.0%} "
                        f"({'; '.join(state.disease.evidence[:3])})")

    from intelligence.physics import LITRES_PER_MM_PER_ACRE
    water_scale = 80.0 * LITRES_PER_MM_PER_ACRE * max(state.land_acres, 0.1)
    factors = factor_attribution(chosen, w, water_scale) if chosen else []

    counterfactuals = []
    if chosen:
        for alt in alternatives:
            if alt.action.key == chosen.action.key:
                continue
            counterfactuals.append({
                "action": alt.action.key,
                "yield_delta_pct": round((alt.yield_frac_mean
                                          - chosen.yield_frac_mean) * 100, 1),
                "water_delta_l": round(alt.water_used_l - chosen.water_used_l, 0),
                "risk_delta_pct": round((alt.disease_risk
                                         - chosen.disease_risk) * 100, 1),
            })

    summary = _plain_language(state, decision, chosen)
    return {"summary": summary, "factors": factors, "evidence": evidence,
            "counterfactuals": counterfactuals,
            "confidence": decision.confidence,
            "growth_stage": state.growth_stage,
            "day_of_cycle": state.days_since_planting}


def _plain_language(state: FarmState, decision: Decision,
                    chosen: SimulatedFuture | None) -> str:
    if decision.tier == "abstain" or chosen is None:
        return ("No recommendation issued — data confidence is insufficient. "
                "Please consult your local agronomist or KVK.")
    parts = [f"Recommend: {chosen.action.label}."]
    if state.soil_moisture:
        parts.append(f"Soil moisture is {state.soil_moisture.value:.0f}% of capacity.")
    if state.rain_prob_pct:
        parts.append(f"Rain probability is {state.rain_prob_pct.value:.0f}%.")
    parts.append(f"Crop is in the {state.growth_stage} stage "
                 f"(day {state.days_since_planting}).")
    parts.append(f"Expected yield: {chosen.yield_frac_mean * 100:.0f}% of potential.")
    parts.append(f"Confidence: {decision.confidence:.0%}.")
    return " ".join(parts)
