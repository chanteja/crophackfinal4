"""
agents/registry.py — the Agent Registry.

The society is *discoverable*, not hard-wired: agents register themselves with
the domains/topics they speak to and their health. The orchestrator asks the
registry "who can contribute here?" rather than importing a fixed list, so a new
agent (e.g. a future Pest Agent) joins the collaboration by registering — no
orchestrator change. The registry also surfaces live health for observability.
"""

from __future__ import annotations

from typing import Optional

from agents.core.base import BaseAgent


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        self._agents[agent.name] = agent

    def unregister(self, name: str) -> None:
        self._agents.pop(name, None)

    def get(self, name: str) -> Optional[BaseAgent]:
        return self._agents.get(name)

    def all(self) -> list[BaseAgent]:
        return list(self._agents.values())

    def for_topic(self, topic: str) -> list[BaseAgent]:
        """Agents with any authority on a topic, best-authority first."""
        rows = [(a, a.authority_on(topic)) for a in self._agents.values()]
        rows = [(a, w) for a, w in rows if w > 0]
        rows.sort(key=lambda t: t[1], reverse=True)
        return [a for a, _ in rows]

    def topics(self) -> set[str]:
        return {t for a in self._agents.values() for t in a.authority}

    def health(self) -> dict[str, dict]:
        return {a.name: a.health_snapshot().__dict__ for a in self._agents.values()}
