"""
resilience/timeout.py — deadline enforcement.

A slow dependency is a failure. ``call_with_timeout`` runs a callable on a worker
thread and abandons it if it exceeds the deadline, raising ``TimeoutError`` so the
fallback path engages immediately rather than the request hanging. (The worker is
left to finish/GC; we never block the farmer on it.)
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FTimeout
from typing import Any, Callable

_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="resilience-timeout")


def call_with_timeout(fn: Callable, timeout_s: float, *args, **kwargs) -> Any:
    if timeout_s <= 0:
        return fn(*args, **kwargs)
    fut = _POOL.submit(fn, *args, **kwargs)
    try:
        return fut.result(timeout=timeout_s)
    except FTimeout:
        raise TimeoutError(f"call exceeded {timeout_s}s deadline")
