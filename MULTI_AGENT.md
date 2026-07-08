# MULTI-AGENT REASONING — CropDoctor V24

> The single centralised reasoning engine is gone. In its place is a **society
> of nine independent specialist agents** that debate, negotiate, and reach
> consensus. The old optimiser survives only as the *Water Agent* — one voice
> among nine, no longer with the final word.

Fully additive: every V1–V23 API and behaviour is unchanged. The V20 pipeline is
still available; V24 adds a *collaborative* path that can run on a `FarmState` or
the live V23 twin.

---

## 1. The nine agents

| Agent | Domain | Owns (authority topics) | Tools |
|---|---|---|---|
| **Weather** | weather | rain_forecast (0.95), irrigation (0.6) | forecast signals |
| **Water** | water | irrigation (0.9) | physics thresholds (ex-central engine) |
| **Disease** | disease | disease_risk (0.95), irrigation (0.25) | agrilearn knowledge graph |
| **Market** | market | sell_timing (0.95) | mandi price + MSP floors |
| **Finance** | finance | budget (0.95), irrigation (0.5) | cost model (physics) |
| **Risk** | risk | risk_level (0.95), irrigation (0.4) | composite downside |
| **Government Scheme** | government_scheme | scheme (1.0) | scheme eligibility KB |
| **Knowledge** | agronomy | agronomy (0.9), disease_risk (0.4) | crop calendar + KG |
| **Planning** | planning | plan (1.0) | sequences the outputs |

Every agent independently **owns**: `memory` (private, per-agent), `reasoning`
(`_reason`), `tools`, `confidence` (per claim), `health` (EWMA success/latency),
and `explanation` (structured rationale on every claim).

---

## 2. Collaboration protocol

```
              ┌── Agent Registry ──┐        (discover who can contribute)
              ▼                    ▼
   1. REASON   every agent forms an independent AgentProposal (claims + confidence)
              │  ── published on the Agent Bus ──
   2. NEGOTIATE agents critique/revise on peer evidence
              │  (Water concedes when Weather forecasts heavy rain)
   3. CONFLICT  incompatible decision claims detected
              │  (irrigate_today vs no_irrigation vs irrigate_half)
   4. ARBITRATE authority × confidence × health  +  hard feasibility vetoes
   5. CONSENSUS surviving claims → primary action + advisories + plan +
              │  confidence + dissent + full trace
              ▼
        FinalRecommendation  (authored by no single component)
```

- **Agent Registry** (`agents/registry.py`) — agents self-register with the
  topics they speak to; the orchestrator discovers contributors rather than
  importing a fixed list. Adding an agent needs no orchestrator change.
- **Agent Bus** (`agents/bus.py`) — inter-agent messaging: broadcast/subscribe
  (circulate proposals & critiques) + request/response (Planning asks Weather).
  Full transcript retained for explainability. In-memory now; maps to Redis
  Streams for multi-process.
- **Negotiation Layer** (`agents/negotiation.py`) — bounded rounds where agents
  critique peers and may revise their own proposal. Independent experts updating
  on each other's evidence.
- **Conflict Resolution** (`agents/conflict.py`) — detects incompatible stances
  on *decision* topics (irrigation, sell_timing, disease_risk) and collects any
  hard **vetoes** (feasibility constraints).
- **Arbitration Engine** (`agents/arbitration.py`) — resolves conflicts by
  `authority(agent,topic) × confidence × health`, after removing veto'd
  (infeasible) stances. So Water's domain authority usually wins irrigation, but
  a high-confidence **Weather** veto (rain, soft/authority) or **Finance** veto
  (over budget, hard/feasibility) can still overturn it.
- **Consensus Engine** (`agents/consensus.py`) — assembles the final
  recommendation: primary action, advisories (schemes, agronomy, risk, rain,
  market), a Planning-sequenced plan, a consensus confidence from
  agreement×confidence×health, recorded dissent, and the full contributor trace.

---

## 3. Two conflict-resolution mechanisms

| Mechanism | Example | Winner |
|---|---|---|
| **Soft (authority-weighted)** | dry soil (Water: irrigate) vs heavy rain (Weather: don't) | Weather — higher authority×confidence on the day |
| **Hard (feasibility veto)** | dry soil (Water: irrigate) vs ₹120 budget (Finance: can't afford) | `no_irrigation` — full/half dose removed as *infeasible* |
| **No conflict** | dry soil, affordable, no rain | Water — `irrigate_today` |

All three are covered by tests (`test_collaboration_*`).

---

## 4. APIs (`/api/v1/agents/*`, additive)

| Method & path | Purpose |
|---|---|
| `POST /decide` | run the society on an explicit context → consensus recommendation |
| `POST /{farm_id}/decide-from-twin` | build context from the live V23 twin, then decide |
| `GET  /health` | live agent health board |
| `GET  /registry` | registered agents, domains, authorities, topics |
| `POST /{farm_id}/outcome` | fan an outcome into every agent's private memory |

Persistence: migration `013` adds `agent_decisions` (final recommendation + full
transcript) for audit. ORM model `AgentDecisionRow`.

---

## 5. Folder structure (new package)

```
agents/
├── core/               contracts.py · base.py · memory.py · health.py
├── registry.py         Agent Registry
├── bus.py              Agent Bus (broadcast + request/response)
├── negotiation.py      Negotiation Layer
├── conflict.py         Conflict Resolution (detection + vetoes)
├── arbitration.py      Arbitration Engine (authority × confidence × health)
├── consensus.py        Consensus Engine (final recommendation)
├── orchestrator.py     collaboration protocol
├── service.py          MultiAgentSystem composition root + context builders
├── specialists/        the nine agents + knowledge_base.py
└── api/                deps.py (singleton) · routes.py

backend/app/
├── models/models.py                       + AgentDecisionRow
├── alembic/versions/013_v24_multi_agent.py
└── api/v1/__init__.py                      agents router registered

tests/test_v24_agents.py                     14 tests
```

---

## 6. Guarantees, verified by tests (`test_v24_agents.py`)

- **Nine independent agents** each reason and own memory/health
  (`test_all_nine_agents_present_and_reason_independently`, `test_agent_owns_private_memory`).
- **Fault isolation** — a throwing agent abstains; the society still decides
  (`test_agent_health_snapshot_and_fault_isolation`).
- **Registry discovery + bus messaging** (`test_registry_discovery_by_topic`,
  `test_bus_broadcast_and_request_response`).
- **Conflict detection + authority arbitration**
  (`test_conflict_detected_on_incompatible_stances`, `test_arbitration_weighs_authority_confidence_health`).
- **Health down-weights an unhealthy agent** (`test_arbitration_health_downweights_unhealthy_agent`).
- **Hard veto removes infeasible options** (`test_arbitration_hard_veto_removes_infeasible_stance`).
- **The recommendation is collaborative** — Weather overrides Water on rain,
  Finance vetoes on budget, all nine contribute, dissent + plan recorded
  (`test_collaboration_*`, `test_recommendation_is_collaborative_and_complete`).
- **No regression** — V20+V21+V22+V23+V24 = **95/95 passing**.

Run: `pytest tests/test_v24_agents.py -q`
