"""
agents/core/memory.py — private, per-agent memory.

Each agent owns an isolated memory namespace: it can remember its past claims and
the outcomes it later learns about, and recall them to inform new reasoning
(e.g. the Water Agent remembering that irrigating this farm last week over-wet
the soil). Backed by an injected dict-like store so it persists in production and
stays in-memory for tests. Agents cannot read each other's memory — influence
flows only through the bus.
"""

from __future__ import annotations

import time
from typing import Any, Optional


class AgentMemory:
    def __init__(self, agent_name: str, store: Optional[dict] = None,
                 max_items: int = 200) -> None:
        self.agent = agent_name
        self._store = store if store is not None else {}
        self.max_items = max_items
        self._store.setdefault(agent_name, {})

    def _ns(self) -> dict:
        return self._store[self.agent]

    def remember(self, key: str, item: Any) -> None:
        log = self._ns().setdefault(key, [])
        log.append({"t": time.time(), "item": item})
        if len(log) > self.max_items:
            del log[0: len(log) - self.max_items]

    def recall(self, key: str, limit: int = 20) -> list[Any]:
        return [e["item"] for e in self._ns().get(key, [])[-limit:]]

    def last(self, key: str) -> Optional[Any]:
        log = self._ns().get(key, [])
        return log[-1]["item"] if log else None
