"""
resilience/fallback.py — fallback routing specification.

A subsystem declares an ordered chain of providers: a PRIMARY, one or more
FALLBACK / BACKUP models, and finally a STATIC safe default that cannot fail.
Each level carries a confidence scale (a backup is trusted less than the primary)
so the envelope's confidence honestly reflects which path answered. The engine
walks the chain until one succeeds; the STATIC level guarantees termination.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from resilience.contracts import FallbackStatus


@dataclass
class Provider:
    name: str
    fn: Callable
    kind: FallbackStatus = FallbackStatus.FALLBACK
    confidence_scale: float = 1.0
    requires_network: bool = True
    timeout_s: float = 2.0


@dataclass
class FallbackChain:
    engine: str
    version: str = "unknown"
    providers: list[Provider] = field(default_factory=list)

    def primary(self, name: str, fn: Callable, *, timeout_s: float = 2.0,
                requires_network: bool = True) -> "FallbackChain":
        self.providers.insert(0, Provider(name, fn, FallbackStatus.PRIMARY, 1.0,
                                          requires_network, timeout_s))
        return self

    def fallback(self, name: str, fn: Callable, *, confidence_scale: float = 0.8,
                 timeout_s: float = 2.0, requires_network: bool = True) -> "FallbackChain":
        self.providers.append(Provider(name, fn, FallbackStatus.FALLBACK,
                                       confidence_scale, requires_network, timeout_s))
        return self

    def backup(self, name: str, fn: Callable, *, confidence_scale: float = 0.65,
               requires_network: bool = False) -> "FallbackChain":
        self.providers.append(Provider(name, fn, FallbackStatus.BACKUP,
                                       confidence_scale, requires_network, 1.5))
        return self

    def static(self, name: str, fn: Callable, *, confidence_scale: float = 0.4
               ) -> "FallbackChain":
        self.providers.append(Provider(name, fn, FallbackStatus.STATIC,
                                       confidence_scale, requires_network=False,
                                       timeout_s=0.0))
        return self
