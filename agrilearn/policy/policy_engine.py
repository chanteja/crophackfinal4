"""
agrilearn/policy/policy_engine.py — blends the learned policy with the model.

The optimizer gives a *utility* per action (model belief). The bandit gives a
*UCB* per action (learned residual + exploration). The decision memory gives an
*empirical reward* per action (what actually happened nearby). PolicyEngine
fuses them into one ranking and decides whether to *exploit* (trust the model)
or *explore* (let the bandit try a plausibly-better arm), returning enough
provenance for the explanation and governance layers to inspect.

Trust in the learned signal scales with evidence (bandit pulls + neighbour
count), so a cold system defers almost entirely to the physics model and only
lets learning steer once it has earned the right to.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from agrilearn.policy.bandit import LinUCBBandit


@dataclass
class PolicyDecision:
    chosen_action: Optional[str]
    mode: str = "exploit"                 # "exploit" | "explore" | "model_only"
    blended: dict[str, float] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)


def _minmax(d: dict[str, float]) -> dict[str, float]:
    if not d:
        return {}
    lo, hi = min(d.values()), max(d.values())
    if hi <= lo:
        return {k: 0.5 for k in d}
    return {k: (v - lo) / (hi - lo) for k, v in d.items()}


class PolicyEngine:
    def __init__(self, bandit: LinUCBBandit) -> None:
        self.bandit = bandit

    def decide(self, context: list[float], *,
               model_utility: dict[str, float],
               neighbor_reward: Optional[dict[str, float]] = None,
               neighbor_n: int = 0,
               model_choice: Optional[str] = None,
               learn_weight_cap: float = 0.6) -> PolicyDecision:
        actions = list(model_utility.keys())
        if not actions:
            return PolicyDecision(chosen_action=None, mode="model_only")

        bandit_scores = self.bandit.scores(context, actions)
        total_pulls = sum(s["pulls"] for s in bandit_scores.values())
        # evidence-scaled trust in the learned signal (0 at cold start)
        evidence = total_pulls + neighbor_n
        learn_w = learn_weight_cap * (evidence / (evidence + 15.0))

        u = _minmax(model_utility)
        b = _minmax({a: bandit_scores[a]["ucb"] for a in actions})
        nb = _minmax(neighbor_reward or {})
        blended: dict[str, float] = {}
        for a in actions:
            model_term = (1.0 - learn_w) * u.get(a, 0.0)
            learn_term = learn_w * (0.6 * b.get(a, 0.0) + 0.4 * nb.get(a, u.get(a, 0.0)))
            blended[a] = round(model_term + learn_term, 5)

        chosen = max(blended, key=lambda a: blended[a])
        if learn_w <= 1e-6:
            mode = "model_only"
        elif model_choice is not None and chosen != model_choice:
            mode = "explore"
        else:
            mode = "exploit"

        return PolicyDecision(
            chosen_action=chosen, mode=mode, blended=blended,
            evidence={"learn_weight": round(learn_w, 4),
                      "bandit_pulls": total_pulls,
                      "neighbor_n": neighbor_n,
                      "bandit_scores": bandit_scores,
                      "model_choice": model_choice})
