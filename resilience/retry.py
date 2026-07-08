"""
resilience/retry.py — retries with exponential backoff + jitter.

Transient failures (a blip, a cold cache, a GC pause) should not surface to the
farmer. ``retry`` re-invokes a callable up to ``retries`` times with capped
exponential backoff and jitter to avoid thundering herds, returning the first
success or raising the last error for the fallback layer to catch.
"""

from __future__ import annotations

import random
import time
from typing import Any, Callable, Optional


def backoff_delay(attempt: int, base: float = 0.05, cap: float = 2.0,
                  jitter: float = 0.3, rng: Optional[random.Random] = None) -> float:
    rng = rng or random
    raw = min(cap, base * (2 ** attempt))
    return raw * (1.0 + jitter * (rng.random() - 0.5) * 2)


def retry(fn: Callable, *args, retries: int = 2, base: float = 0.0,
          sleep: Callable[[float], None] = time.sleep,
          rng: Optional[random.Random] = None, **kwargs) -> Any:
    last_exc: Optional[BaseException] = None
    for attempt in range(retries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:                     # noqa: BLE001
            last_exc = exc
            if attempt < retries and base > 0:
                sleep(backoff_delay(attempt, base=base, rng=rng))
    if last_exc:
        raise last_exc
    raise RuntimeError("retry: no attempts made")
