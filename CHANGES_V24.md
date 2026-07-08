# CHANGES V24 — Multi-Agent Reasoning

Replaces the single centralised reasoning engine with a **society of nine
independent specialist agents** that collaborate to produce the recommendation.
Fully additive; no existing API changed. See `MULTI_AGENT.md`.

## New package `agents/`
- **core/** — `contracts.py` (AgentContext, Claim, AgentProposal, AgentMessage),
  `base.py` (BaseAgent: memory, reasoning, tools, confidence, health,
  explanation, fault isolation), `memory.py`, `health.py`.
- **specialists/** — Weather, Water (the former central engine), Disease,
  Market, Finance, Risk, Government-Scheme, Knowledge, Planning + `knowledge_base.py`.
- **registry.py** — Agent Registry (discovery by topic).
- **bus.py** — Agent Bus (broadcast/subscribe + request/response, transcript).
- **negotiation.py** — Negotiation Layer (peers critique/revise).
- **conflict.py** — Conflict Resolution (incompatible stances + hard vetoes).
- **arbitration.py** — Arbitration Engine (authority × confidence × health,
  minus veto'd/infeasible stances).
- **consensus.py** — Consensus Engine (final recommendation + plan + dissent + trace).
- **orchestrator.py** — the reason→negotiate→conflict→arbitrate→consensus protocol.
- **service.py** — `MultiAgentSystem` + context builders (FarmState / live twin).

## Database (`alembic upgrade head` → migration 013)
New table `agent_decisions` (final recommendation + full agent transcript).

## APIs (additive) — `/api/v1/agents`
`decide`, `{farm_id}/decide-from-twin`, `health`, `registry`, `{farm_id}/outcome`.

## Tests
`tests/test_v24_agents.py` — 14 tests (independent agents, fault isolation,
registry/bus, conflict, authority arbitration, health down-weighting, hard veto,
end-to-end collaboration: rain override + budget veto + normal irrigate). Full
suite: **95/95 passing**.
