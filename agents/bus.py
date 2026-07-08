"""
agents/bus.py — the Agent Bus (inter-agent messaging).

Agents never call each other directly; they communicate over the bus. It carries
two patterns:

  • broadcast/subscribe  — an agent PROPOSES or CRITIQUEs to all listeners
    (used by the negotiation layer to circulate proposals);
  • request/response     — an agent asks a named peer for information
    (e.g. Planning asks Weather for the rain outlook) and gets a direct reply.

Synchronous and deterministic in-process here; the same surface maps onto Redis
Streams for multi-process deployments. Every message is retained in a transcript
so the entire collaboration is auditable/explainable.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from agents.core.contracts import AgentMessage, MessageKind

Handler = Callable[[AgentMessage], None]
Responder = Callable[[AgentMessage], dict[str, Any]]


class AgentBus:
    def __init__(self) -> None:
        self._subscribers: list[Handler] = []
        self._responders: dict[str, Responder] = {}     # agent_name → responder
        self.transcript: list[AgentMessage] = []

    # broadcast / subscribe
    def subscribe(self, handler: Handler) -> None:
        self._subscribers.append(handler)

    def publish(self, msg: AgentMessage) -> None:
        self.transcript.append(msg)
        for h in self._subscribers:
            try:
                h(msg)
            except Exception:
                pass          # a bad listener must not stall the bus

    # request / response
    def register_responder(self, agent_name: str, responder: Responder) -> None:
        self._responders[agent_name] = responder

    def request(self, sender: str, to: str, topic: str,
                payload: Optional[dict] = None) -> dict[str, Any]:
        req = AgentMessage(sender=sender, kind=MessageKind.REQUEST, topic=topic,
                           payload=payload or {}, to=to)
        self.transcript.append(req)
        responder = self._responders.get(to)
        if responder is None:
            return {}
        try:
            resp = responder(req)
        except Exception:
            resp = {}
        self.transcript.append(AgentMessage(sender=to, kind=MessageKind.RESPONSE,
                                            topic=topic, payload=resp, to=sender))
        return resp

    def clear_transcript(self) -> None:
        self.transcript = []
