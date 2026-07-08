"""
resilience/offline.py — offline mode.

When connectivity or shared dependencies vanish, the platform must keep serving
from local-only paths (on-device physics, cached last-known-good, static
defaults). ``OfflineMode`` is a probe-driven flag the engines consult to skip
network providers instead of waiting for them to time out — turning an outage
into a graceful, instant degradation.
"""

from __future__ import annotations

import time
from typing import Callable, Optional


class OfflineMode:
    def __init__(self, *, probe: Optional[Callable[[], bool]] = None,
                 recheck_s: float = 5.0, clock=time.monotonic) -> None:
        self._probe = probe
        self.recheck_s = recheck_s
        self._clock = clock
        self._online = True
        self._checked = -1e9
        self._forced: Optional[bool] = None

    def force(self, offline: bool) -> None:
        self._forced = offline

    @property
    def offline(self) -> bool:
        if self._forced is not None:
            return self._forced
        now = self._clock()
        if self._probe and (now - self._checked) >= self.recheck_s:
            try:
                self._online = bool(self._probe())
            except Exception:
                self._online = False
            self._checked = now
        return not self._online

    def allows(self, requires_network: bool) -> bool:
        return (not requires_network) or (not self.offline)
