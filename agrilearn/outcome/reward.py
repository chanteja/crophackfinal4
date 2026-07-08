"""
agrilearn/outcome/reward.py — scalar reward from a heterogeneous outcome.

Outcomes arrive partial (sometimes only yield, sometimes only disease, sometimes
only "did you follow the advice?"). We map whatever is available onto a single
reward ∈ [0,1] plus an ``attributable`` flag — because a good yield after the
farmer *ignored* our advice must not credit our action. Attribution honesty is
what keeps the bandit from learning superstitions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class Reward:
    value: float
    attributable: bool
    components: dict[str, float]


def compute_reward(outcome: dict[str, Any],
                   predicted: Optional[dict[str, Any]] = None) -> Reward:
    predicted = predicted or {}
    comps: dict[str, float] = {}

    yfrac = outcome.get("actual_yield_frac")
    if yfrac is not None:
        comps["yield"] = max(0.0, min(1.0, float(yfrac)))

    # Disease avoidance: reward is higher when a confidently-predicted disease
    # did NOT occur, or a low-risk call was correct.
    if outcome.get("disease_occurred") is not None:
        occurred = bool(outcome["disease_occurred"])
        pred_prob = float(predicted.get("disease_prob", 0.0) or 0.0)
        # Brier-style: closer prediction → higher sub-reward
        comps["disease"] = round(1.0 - (pred_prob - (1.0 if occurred else 0.0)) ** 2, 4)

    if not comps:
        comps["neutral"] = 0.5

    # weighted blend (yield dominates when present)
    if "yield" in comps and "disease" in comps:
        value = 0.7 * comps["yield"] + 0.3 * comps["disease"]
    else:
        value = next(iter(comps.values()))

    attributable = outcome.get("action_followed", True) is not False
    return Reward(value=round(value, 4), attributable=attributable, components=comps)
