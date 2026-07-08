"""
resilience/cache.py — the cache hierarchy (L1 → L2 → L3 last-known-good).

Three tiers with widening TTLs:
  L1  in-process, seconds — hottest, fastest;
  L2  shared (Redis in prod), minutes — survives a single node;
  L3  last-known-good, no expiry — the safety net.

On a fresh miss the caller can accept a STALE L3 answer (stale-while-revalidate):
a slightly old recommendation beats no recommendation. Writes populate all tiers,
so the last good result is always retained for degraded/offline serving.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class _Tier:
    ttl: float
    store: dict[str, tuple[float, Any]] = field(default_factory=dict)


@dataclass
class CacheResult:
    value: Any
    tier: str
    stale: bool


class CacheHierarchy:
    def __init__(self, *, l1_ttl: float = 60.0, l2_ttl: float = 3600.0,
                 clock=time.time) -> None:
        self.l1 = _Tier(l1_ttl)
        self.l2 = _Tier(l2_ttl)
        self.l3 = _Tier(float("inf"))              # last-known-good, never expires
        self._clock = clock

    def set(self, key: str, value: Any) -> None:
        now = self._clock()
        for tier in (self.l1, self.l2, self.l3):
            tier.store[key] = (now, value)

    def _fresh(self, tier: _Tier, key: str) -> Optional[Any]:
        entry = tier.store.get(key)
        if entry and (self._clock() - entry[0]) < tier.ttl:
            return entry[1]
        return None

    def get(self, key: str, *, allow_stale: bool = False) -> Optional[CacheResult]:
        v = self._fresh(self.l1, key)
        if v is not None:
            return CacheResult(v, "L1", False)
        v = self._fresh(self.l2, key)
        if v is not None:
            self.l1.store[key] = (self._clock(), v)      # promote
            return CacheResult(v, "L2", False)
        if allow_stale:
            lkg = self.l3.store.get(key)
            if lkg:
                return CacheResult(lkg[1], "L3", True)   # stale but usable
        return None

    def last_known_good(self, key: str) -> Optional[Any]:
        e = self.l3.store.get(key)
        return e[1] if e else None

    def stats(self) -> dict[str, int]:
        return {"l1": len(self.l1.store), "l2": len(self.l2.store),
                "l3": len(self.l3.store)}
