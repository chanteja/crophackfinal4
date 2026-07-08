"""
twin/simulation/future.py — future simulation from the LIVE state.

The V20 Monte-Carlo engine is excellent; V23 does not replace it — it *feeds it
reality*. Instead of estimating current state from a single weather pull, the
simulator seeds ``intelligence.simulation`` from the continuously-synchronised
twin (fused soil sensors, NDVI-corrected stress, live disease severity). Same
rigorous P10/mean/P90 futures, now anchored to what is actually happening on the
farm right now.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Optional

from intelligence import simulation as sim
from intelligence.state import Action


class FutureSimulator:
    def simulate(self, state, *, irrigation_saving_pct: float = 0.0,
                 actions: Optional[list[Action]] = None, n_samples: int = 300,
                 seed: Optional[int] = 42) -> list[dict[str, Any]]:
        fs = state.to_farm_state()
        acts = actions or sim.candidate_actions(fs, irrigation_saving_pct)
        futures = sim.simulate_all(fs, acts, n_samples=n_samples, seed=seed)
        out = []
        for f in futures:
            d = {"action": f.action.key, "label": f.action.label,
                 "yield_frac_mean": f.yield_frac_mean,
                 "yield_frac_p10": f.yield_frac_p10,
                 "yield_frac_p90": f.yield_frac_p90,
                 "disease_risk": f.disease_risk,
                 "water_used_l": f.water_used_l,
                 "profit_index_mean": f.profit_index_mean,
                 "profit_index_sigma": f.profit_index_sigma,
                 "n_samples": f.n_samples}
            out.append(d)
        return out
