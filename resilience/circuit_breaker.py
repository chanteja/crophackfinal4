"""
resilience/circuit_breaker.py — the circuit breaker (closed / open / half-open).

Stops hammering a failing dependency: after ``failure_threshold`` consecutive
failures the circuit OPENS and calls are short-circuited (instant fallback) for
``reset_timeout`` seconds; then it goes HALF-OPEN and admits a probe. A probe
success closes it; a failure re-opens it. This both protects the failing service
and gives callers an instant, predictable degraded path instead of a hang.
"""

from __future__ import annotations

import time
from enum import Enum
from typing import Callable


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(self, *, failure_threshold: int = 5, reset_timeout: float = 30.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.failure_threshold = failure_threshold
        self.reset_timeout = reset_timeout
        self._clock = clock
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = 0.0

    @property
    def state(self) -> CircuitState:
        if self._state == CircuitState.OPEN and \
                (self._clock() - self._opened_at) >= self.reset_timeout:
            self._state = CircuitState.HALF_OPEN     # time to probe
        return self._state

    def allow(self) -> bool:
        return self.state in (CircuitState.CLOSED, CircuitState.HALF_OPEN)

    def record_success(self) -> None:
        self._failures = 0
        self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        self._failures += 1
        if self.state == CircuitState.HALF_OPEN or self._failures >= self.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = self._clock()
