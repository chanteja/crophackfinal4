"""
agrilearn/params/param_store.py — versioned, scoped learned parameters.

Scope resolution is most-specific-first:

    district:Warangal  ►  crop:Rice  ►  global  ►  hard-coded default

So a parameter starts globally at its cold-start prior and, as a region or crop
accumulates outcome evidence, that niche gets its own sharper value without
disturbing everyone else. This is *how* the system gets better for a farmer as
more farmers *near them* use it — a local network effect, not just a global one.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from agrilearn.params import defaults
from agrilearn.repositories.base import LearnedParam, PlatformRepo


class ParamStore:
    def __init__(self, repo: PlatformRepo) -> None:
        self.repo = repo

    # ── raw access ────────────────────────────────────────────────────────
    def resolve(self, name: str, scopes: list[str], default: Any) -> Any:
        """Return the value from the most specific scope that has one."""
        for scope in scopes:
            p = self.repo.get_param(name, scope)
            if p is not None:
                return p.value
        return default

    def get_param(self, name: str, scope: str) -> Optional[LearnedParam]:
        return self.repo.get_param(name, scope)

    def set(self, name: str, scope: str, value: Any, n_observations: int = 0) -> LearnedParam:
        existing = self.repo.get_param(name, scope)
        version = (existing.version + 1) if existing else 1
        p = LearnedParam(name=name, scope=scope, value=value,
                         n_observations=n_observations, version=version,
                         updated_at=time.time())
        self.repo.put_param(p)
        return p

    @staticmethod
    def scopes(district: Optional[str] = None, crop: Optional[str] = None) -> list[str]:
        s: list[str] = []
        if district:
            s.append(f"district:{district}")
        if crop:
            s.append(f"crop:{crop}")
        s.append("global")
        return s


class LearnedConstants:
    """Facade the pipeline calls instead of importing V20 static constants.

    Each method degrades gracefully to the cold-start default, so a brand-new
    deployment behaves *exactly* like V20 and only diverges as it learns.
    """

    def __init__(self, store: ParamStore) -> None:
        self.store = store

    def source_trust(self, source: str, *, district=None, crop=None) -> float:
        return float(self.store.resolve(
            f"source_trust.{source}", ParamStore.scopes(district, crop),
            defaults.SOURCE_TRUST.get(source, 0.5)))

    def channel_trust(self, channel: str, *, district=None, crop=None) -> float:
        return float(self.store.resolve(
            f"channel_trust.{channel}", ParamStore.scopes(district, crop),
            defaults.CHANNEL_TRUST.get(channel, 0.5)))

    def stress_threshold(self, stage: str, *, district=None, crop=None) -> float:
        return float(self.store.resolve(
            f"stress_threshold.{stage}", ParamStore.scopes(district, crop),
            defaults.STRESS_THRESHOLD.get(stage, 55.0)))

    def disease_prior(self, *, district=None, crop=None) -> dict[str, float]:
        return dict(self.store.resolve(
            "disease_prior", ParamStore.scopes(district, crop),
            defaults.DISEASE_PRIOR))

    def ky_yield_response(self, *, district=None, crop=None) -> float:
        return float(self.store.resolve(
            "ky_yield_response", ParamStore.scopes(district, crop),
            defaults.KY_YIELD_RESPONSE))

    def utility_weights(self, *, district=None, crop=None) -> dict[str, float]:
        return dict(self.store.resolve(
            "utility_weights", ParamStore.scopes(district, crop),
            defaults.UTILITY_WEIGHTS))

    def disease_calibration_knots(self, *, district=None, crop=None) -> list:
        return list(self.store.resolve(
            "calibration.disease", ParamStore.scopes(district, crop), []))
