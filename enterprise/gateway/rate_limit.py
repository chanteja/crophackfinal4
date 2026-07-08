"""
enterprise/gateway/rate_limit.py — per-tenant token-bucket rate limiting.

Each API key gets a token bucket sized by its plan; requests consume a token and
are refilled continuously. Smooth (no fixed-window bursts), O(1), and fair per
tenant. Returns a retry-after so clients can back off politely.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

# requests per minute by plan
PLAN_LIMITS = {"starter": 60, "pro": 600, "enterprise": 6000, "trial": 20}


@dataclass
class _Bucket:
    capacity: float
    tokens: float
    refill_per_sec: float
    updated: float


@dataclass
class RateResult:
    allowed: bool
    remaining: float
    retry_after_s: float = 0.0
    limit_rpm: int = 0


class RateLimiter:
    def __init__(self, *, clock=time.time) -> None:
        self._buckets: dict[str, _Bucket] = {}
        self._clock = clock

    def _bucket(self, key: str, rpm: int) -> _Bucket:
        b = self._buckets.get(key)
        cap = float(rpm)
        if b is None:
            b = _Bucket(cap, cap, rpm / 60.0, self._clock())
            self._buckets[key] = b
        return b

    def check(self, key: str, plan: str = "starter", cost: float = 1.0) -> RateResult:
        rpm = PLAN_LIMITS.get(plan, PLAN_LIMITS["starter"])
        b = self._bucket(key, rpm)
        now = self._clock()
        b.tokens = min(b.capacity, b.tokens + (now - b.updated) * b.refill_per_sec)
        b.updated = now
        if b.tokens >= cost:
            b.tokens -= cost
            return RateResult(True, round(b.tokens, 2), 0.0, rpm)
        deficit = cost - b.tokens
        return RateResult(False, round(b.tokens, 2),
                          round(deficit / b.refill_per_sec, 3), rpm)
