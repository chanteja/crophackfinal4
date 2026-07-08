"""
intelligence/reliability.py — Phase 8: Reliability Engine.

Every engine call goes through run_engine(): the orchestrator never assumes
success. Provides:
  - bounded retries with exponential backoff
  - ordered fallback chains (Failure Matrix, WP-8) with confidence discounting
  - a lightweight in-process circuit breaker per engine
  - the universal EngineOutput envelope (result, confidence, latency,
    fallback_used, retry_count, status)

Async-first; sync callables are supported via asyncio.to_thread.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

from intelligence.state import EngineOutput, EngineStatus

logger = logging.getLogger("cropdoctor.intelligence.reliability")

FALLBACK_CONFIDENCE_DISCOUNT = 0.75  # each fallback level multiplies confidence


@dataclass
class Breaker:
    failures: int = 0
    opened_at: float = 0.0
    threshold: int = 3
    cooldown_s: float = 60.0

    @property
    def open(self) -> bool:
        if self.failures < self.threshold:
            return False
        if time.time() - self.opened_at > self.cooldown_s:
            self.failures = 0  # half-open: allow a probe
            return False
        return True

    def record_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = time.time()

    def record_success(self) -> None:
        self.failures = 0


_BREAKERS: dict[str, Breaker] = {}


def breaker_for(engine: str) -> Breaker:
    return _BREAKERS.setdefault(engine, Breaker())


@dataclass
class FallbackStep:
    name: str
    fn: Callable[..., Any]
    confidence: float = 1.0     # intrinsic confidence of this source


async def _call(fn: Callable, *args, timeout_s: float, **kwargs) -> Any:
    if asyncio.iscoroutinefunction(fn):
        return await asyncio.wait_for(fn(*args, **kwargs), timeout=timeout_s)
    return await asyncio.wait_for(asyncio.to_thread(fn, *args, **kwargs),
                                  timeout=timeout_s)


async def run_engine(engine: str, chain: list[FallbackStep], *args,
                     retries: int = 1, timeout_s: float = 8.0,
                     backoff_s: float = 0.25, **kwargs) -> EngineOutput:
    """
    Execute the primary step (chain[0]) with retries; on exhaustion walk the
    fallback chain. Confidence is discounted per fallback level. If the
    circuit breaker for this engine is open, skip straight to fallbacks.
    """
    start = time.monotonic()
    brk = breaker_for(engine)
    total_retries = 0
    first_error: str | None = None
    start_idx = 1 if (brk.open and len(chain) > 1) else 0
    if start_idx == 1:
        logger.warning("Circuit open for %s — skipping primary", engine)

    for level, step in enumerate(chain[start_idx:], start=start_idx):
        attempts = (retries + 1) if level == start_idx else 1
        for attempt in range(attempts):
            try:
                result = await _call(step.fn, *args, timeout_s=timeout_s, **kwargs)
                latency = (time.monotonic() - start) * 1000.0
                if level == 0:
                    brk.record_success()
                conf = step.confidence * (FALLBACK_CONFIDENCE_DISCOUNT ** level)
                return EngineOutput(
                    engine=engine,
                    status=EngineStatus.OK if level == 0 else EngineStatus.DEGRADED,
                    result=result,
                    confidence=round(conf, 3),
                    latency_ms=round(latency, 1),
                    fallback_used=None if level == 0 else step.name,
                    retry_count=total_retries,
                )
            except Exception as exc:  # noqa: BLE001 — reliability boundary
                total_retries += 1 if attempt < attempts - 1 else 0
                first_error = first_error or f"{type(exc).__name__}: {exc}"
                if level == 0:
                    brk.record_failure()
                logger.warning("%s step=%s attempt=%d failed: %s",
                               engine, step.name, attempt, exc)
                if attempt < attempts - 1:
                    await asyncio.sleep(backoff_s * (2 ** attempt))

    return EngineOutput(engine=engine, status=EngineStatus.FAILED,
                        confidence=0.0,
                        latency_ms=round((time.monotonic() - start) * 1000.0, 1),
                        retry_count=total_retries, error=first_error)
