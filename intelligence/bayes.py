"""
intelligence/bayes.py — Work Package 5: Bayesian Updating.

New evidence updates beliefs instead of replacing them:

    weather prior → vision top-3 likelihood → farmer symptom report → posterior

Categorical Bayes over the disease hypothesis space plus an explicit
"unknown" residual that captures out-of-distribution possibilities — the
model always retains humility mass.
"""

from __future__ import annotations

import logging

from intelligence.state import DiseaseBelief

logger = logging.getLogger("cropdoctor.intelligence.bayes")

# Sensor model calibration: how much to trust each evidence channel.
# Likelihood ratio applied = 1 + trust × (channel_prob_scaled).
CHANNEL_TRUST = {"vision_onnx": 0.85, "vision_llm": 0.55, "symptom_report": 0.45,
                 "regional_heatmap": 0.35}

UNKNOWN_FLOOR = 0.02   # never claim total certainty


def _normalize(probs: dict[str, float], unknown: float) -> dict[str, float]:
    total = sum(probs.values()) + unknown
    if total <= 0:
        return {}
    scale = (1.0 - UNKNOWN_FLOOR) / total if total > (1.0 - UNKNOWN_FLOOR) else 1.0
    return {k: v * scale for k, v in probs.items()}


def update_with_vision(prior: DiseaseBelief, top_k: dict[str, float],
                       channel: str = "vision_onnx",
                       image_quality: float = 1.0) -> DiseaseBelief:
    """
    Bayes update: posterior ∝ prior × likelihood.
    top_k: {disease: model_probability}. image_quality ∈ [0,1] tempers the
    likelihood (blurry image → evidence counts for less).
    """
    trust = CHANNEL_TRUST.get(channel, 0.5) * max(0.1, min(1.0, image_quality))
    hypotheses = set(prior.probs) | set(top_k)
    posterior: dict[str, float] = {}
    for d in hypotheses:
        p_prior = prior.probs.get(d, 0.02)  # small prior for newly seen diseases
        p_like = top_k.get(d, 0.05)
        # Tempered likelihood: like^trust keeps weak sensors from dominating
        posterior[d] = p_prior * (p_like ** trust)
    unknown = prior.unknown_mass * (0.05 ** trust)  # evidence shrinks unknown mass
    total = sum(posterior.values()) + unknown
    posterior = {d: v / total * (1.0 - max(UNKNOWN_FLOOR, unknown / total))
                 for d, v in posterior.items()} if total > 0 else {}
    ev = prior.evidence + [f"{channel}:top={max(top_k, key=top_k.get)}"
                           f"({max(top_k.values()):.2f},q={image_quality:.2f})"]
    return DiseaseBelief(probs={k: round(v, 4) for k, v in posterior.items()}, evidence=ev)


def update_with_symptoms(prior: DiseaseBelief,
                         matched: dict[str, int]) -> DiseaseBelief:
    """
    matched: {disease: number_of_matched_symptom_keywords}.
    Each matched symptom multiplies that hypothesis by a bounded factor.
    """
    if not matched:
        return prior
    posterior = dict(prior.probs)
    for d, n in matched.items():
        factor = min(3.0, 1.0 + 0.5 * n)
        posterior[d] = posterior.get(d, 0.02) * factor
    total = sum(posterior.values()) + prior.unknown_mass
    posterior = {d: v / total for d, v in posterior.items()}
    ev = prior.evidence + [f"symptoms:{matched}"]
    return DiseaseBelief(probs={k: round(v, 4) for k, v in posterior.items()}, evidence=ev)


def confidence(belief: DiseaseBelief) -> float:
    """
    Decision confidence from the posterior: margin between top-1 and top-2,
    penalized by unknown mass. Not the raw top probability — a 0.4 vs 0.39
    posterior is genuinely uncertain even if 0.4 looks 'high'.
    """
    if not belief.probs:
        return 0.0
    ranked = sorted(belief.probs.values(), reverse=True)
    top1 = ranked[0]
    top2 = ranked[1] if len(ranked) > 1 else 0.0
    margin = top1 - top2
    return round(max(0.0, min(0.99, top1 * 0.6 + margin * 0.4
                              - belief.unknown_mass * 0.5)), 3)
