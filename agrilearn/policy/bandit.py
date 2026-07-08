"""
agrilearn/policy/bandit.py — LinUCB contextual bandit (disjoint per-arm).

Why a bandit and not just the utility optimizer? The optimizer is a *model* of
reality (physics + priors). The bandit learns the *residual* — where reality
disagrees with the model, per context. Over time it discovers, e.g., "for drip
irrigation on black soil in this district, delaying a day beats irrigating now,
even though the simulator slightly favours irrigating." That knowledge is
learned only from *our* outcomes and cannot be copied.

State (per arm a): A_a = ridge design matrix (dxd), b_a = reward-weighted
context sum (d). theta_a = A_a^{-1} b_a. Score = theta·x + alpha*sqrt(x A^{-1} x)
— exploitation + an uncertainty bonus that shrinks as an arm is pulled in
similar contexts. Everything persists as JSON in PolicyState.
"""

from __future__ import annotations

from typing import Optional

import numpy as np

from agrilearn.repositories.base import PolicyState, PlatformRepo


class LinUCBBandit:
    def __init__(self, dim: int, repo: PlatformRepo, *, key: str = "irrigation",
                 alpha: float = 0.6, ridge: float = 1.0) -> None:
        self.dim = dim
        self.repo = repo
        self.key = key
        self.alpha = alpha
        self.ridge = ridge
        self._arms: dict[str, dict[str, np.ndarray]] = {}
        self._n_updates = 0
        self._load()

    # ── persistence ───────────────────────────────────────────────────────
    def _load(self) -> None:
        st = self.repo.get_policy(self.key)
        if not st:
            return
        self._n_updates = st.n_updates
        for arm, blob in st.payload.get("arms", {}).items():
            self._arms[arm] = {
                "A": np.array(blob["A"], dtype=float),
                "b": np.array(blob["b"], dtype=float),
                "n": int(blob.get("n", 0)),
            }

    def save(self) -> None:
        payload = {"dim": self.dim, "alpha": self.alpha,
                   "arms": {arm: {"A": v["A"].tolist(), "b": v["b"].tolist(),
                                  "n": int(v.get("n", 0))}
                            for arm, v in self._arms.items()}}
        self.repo.put_policy(PolicyState(key=self.key, payload=payload,
                                         n_updates=self._n_updates))

    # ── arm bookkeeping ───────────────────────────────────────────────────
    def _arm(self, action: str) -> dict[str, np.ndarray]:
        if action not in self._arms:
            self._arms[action] = {"A": self.ridge * np.eye(self.dim),
                                  "b": np.zeros(self.dim), "n": 0}
        return self._arms[action]

    def pulls(self, action: str) -> int:
        """Exact number of times this arm has been updated (in similar or any
        context). Persisted per-arm so it survives reload."""
        arm = self._arms.get(action)
        return int(arm["n"]) if arm else 0

    # ── scoring ───────────────────────────────────────────────────────────
    def scores(self, context: list[float],
               actions: list[str]) -> dict[str, dict[str, float]]:
        x = np.asarray(context, dtype=float)
        out: dict[str, dict[str, float]] = {}
        for a in actions:
            arm = self._arm(a)
            A_inv = np.linalg.inv(arm["A"])
            theta = A_inv @ arm["b"]
            mean = float(theta @ x)
            bonus = float(self.alpha * np.sqrt(max(0.0, x @ A_inv @ x)))
            out[a] = {"ucb": round(mean + bonus, 5),
                      "mean": round(mean, 5),
                      "explore_bonus": round(bonus, 5),
                      "pulls": self.pulls(a)}
        return out

    def recommend(self, context: list[float], actions: list[str]) -> Optional[str]:
        if not actions:
            return None
        sc = self.scores(context, actions)
        return max(sc, key=lambda a: sc[a]["ucb"])

    # ── learning ──────────────────────────────────────────────────────────
    def update(self, context: list[float], action: str, reward: float) -> None:
        x = np.asarray(context, dtype=float)
        arm = self._arm(action)
        arm["A"] = arm["A"] + np.outer(x, x)
        arm["b"] = arm["b"] + reward * x
        arm["n"] = int(arm.get("n", 0)) + 1
        self._n_updates += 1
