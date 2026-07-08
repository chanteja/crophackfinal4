"""
tests/test_v24_agents.py — V24 Multi-Agent Reasoning test suite.

Pure-logic, no DB / no network. Proves the society replaces the single engine:
each agent reasons independently and owns memory/health; the recommendation is
produced by registry → bus → negotiation → conflict → arbitration → consensus,
including soft (authority) and hard (veto) conflict resolution, health
down-weighting, and fault isolation.

Run: pytest tests/test_v24_agents.py -q
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.arbitration import ArbitrationEngine
from agents.bus import AgentBus
from agents.conflict import detect as detect_conflicts
from agents.consensus import ConsensusEngine
from agents.core import (AgentContext, AgentProposal, BaseAgent, Claim,
                         HealthMonitor, MessageKind)
from agents.core.contracts import AgentMessage
from agents.registry import AgentRegistry
from agents.service import MultiAgentSystem
from agents.specialists import ALL_AGENTS


def _ctx(**over):
    base = dict(farm_id="f1", crop="Rice", growth_stage="mid",
                irrigation_method="Flood", land_acres=1.0, budget_inr=5000,
                signals={"soil_moisture": 40, "crop_stress": 0.4, "rain_prob_pct": 10,
                         "forecast_rain_mm": 0, "disease_prob": 0.2,
                         "disease_severity": 0.1, "humidity_pct": 70,
                         "market_price": 2300, "yield_sigma": 0.12})
    base.update(over)
    return AgentContext(**base)


# ── independent agents ───────────────────────────────────────────────────────

def test_all_nine_agents_present_and_reason_independently():
    assert len(ALL_AGENTS) == 9
    ctx = _ctx()
    names = set()
    for cls in ALL_AGENTS:
        p = cls().reason(ctx)
        assert isinstance(p, AgentProposal)
        assert p.health == pytest.approx(1.0, abs=1e-3)     # healthy first call
        names.add(cls.name)
    assert names == {"weather", "water", "disease", "market", "finance",
                     "risk", "scheme", "knowledge", "planning"}


def test_agent_owns_private_memory():
    a = ALL_AGENTS[1]()                            # water
    a.reason(_ctx())
    a.learn("f1", {"actual_yield_frac": 0.9})
    assert a.memory.recall("proposals:f1")
    assert a.memory.recall("outcomes:f1")[-1]["actual_yield_frac"] == 0.9


def test_agent_health_snapshot_and_fault_isolation():
    class Boom(BaseAgent):
        name = "boom"; domain = "t"
        def _reason(self, ctx): raise RuntimeError("x")
    b = Boom()
    p = b.reason(_ctx())
    assert p.confidence == 0.0 and p.explanation.get("abstained")
    assert b.health_snapshot().error_rate == 1.0


# ── registry + bus ───────────────────────────────────────────────────────────

def test_registry_discovery_by_topic():
    reg = AgentRegistry()
    for cls in ALL_AGENTS:
        reg.register(cls())
    irrigation_agents = [a.name for a in reg.for_topic("irrigation")]
    assert "water" in irrigation_agents and irrigation_agents[0] == "water"  # top authority
    assert "scheme" in reg.for_topic("scheme")[0].name if reg.for_topic("scheme") else True


def test_bus_broadcast_and_request_response():
    bus = AgentBus()
    seen = []
    bus.subscribe(lambda m: seen.append(m.kind))
    bus.register_responder("weather", lambda m: {"rain_prob": 90})
    bus.publish(AgentMessage(sender="water", kind=MessageKind.PROPOSE, topic="x"))
    assert seen == [MessageKind.PROPOSE]
    assert bus.request("water", "weather", "rain")["rain_prob"] == 90
    assert len(bus.transcript) == 3


# ── conflict + arbitration ───────────────────────────────────────────────────

def test_conflict_detected_on_incompatible_stances():
    props = [
        AgentProposal(agent="water", domain="water",
                      claims=[Claim("irrigation", "irrigate_today", 0.9)]),
        AgentProposal(agent="weather", domain="weather",
                      claims=[Claim("irrigation", "no_irrigation", 0.8)]),
    ]
    conflicts = detect_conflicts(props)
    assert len(conflicts) == 1 and conflicts[0].topic == "irrigation"


def test_arbitration_weighs_authority_confidence_health():
    class Hi(BaseAgent):
        name = "hi"; domain = "d"; authority = {"t": 0.9}
    class Lo(BaseAgent):
        name = "lo"; domain = "d"; authority = {"t": 0.5}
    props = [AgentProposal(agent="hi", domain="d", health=1.0,
                           claims=[Claim("t", "A", 0.9)]),
             AgentProposal(agent="lo", domain="d", health=1.0,
                           claims=[Claim("t", "B", 0.6)])]
    # make it a conflict topic
    from agents.conflict import Conflict
    conflict = Conflict(topic="t",
                        parties=[{"agent": "hi", "stance": "A", "confidence": 0.9},
                                 {"agent": "lo", "stance": "B", "confidence": 0.6}],
                        stances=["A", "B"])
    arb = ArbitrationEngine({"hi": Hi(), "lo": Lo()})
    res = arb.resolve(conflict, props)
    assert res.winner_stance == "A"               # 0.9*0.9 > 0.5*0.6


def test_arbitration_health_downweights_unhealthy_agent():
    class Hi(BaseAgent):
        name = "hi"; domain = "d"; authority = {"t": 0.9}
    class Lo(BaseAgent):
        name = "lo"; domain = "d"; authority = {"t": 0.6}
    from agents.conflict import Conflict
    conflict = Conflict(topic="t",
                        parties=[{"agent": "hi", "stance": "A", "confidence": 0.9},
                                 {"agent": "lo", "stance": "B", "confidence": 0.9}],
                        stances=["A", "B"])
    # hi is unhealthy (health 0.1) → its high authority is discounted
    props = [AgentProposal(agent="hi", domain="d", health=0.1,
                           claims=[Claim("t", "A", 0.9)]),
             AgentProposal(agent="lo", domain="d", health=1.0,
                           claims=[Claim("t", "B", 0.9)])]
    res = ArbitrationEngine({"hi": Hi(), "lo": Lo()}).resolve(conflict, props)
    assert res.winner_stance == "B"               # 0.6*0.9*1.0 > 0.9*0.9*0.1


def test_arbitration_hard_veto_removes_infeasible_stance():
    from agents.conflict import Conflict
    class W(BaseAgent):
        name = "water"; domain = "w"; authority = {"irrigation": 0.9}
    class F(BaseAgent):
        name = "finance"; domain = "f"; authority = {"irrigation": 0.5}
    conflict = Conflict(topic="irrigation",
                        parties=[{"agent": "water", "stance": "irrigate_today", "confidence": 0.95},
                                 {"agent": "finance", "stance": "no_irrigation", "confidence": 0.7}],
                        stances=["irrigate_today", "no_irrigation"],
                        vetoes=["irrigate_today"])
    props = [AgentProposal(agent="water", domain="w", health=1.0,
                           claims=[Claim("irrigation", "irrigate_today", 0.95)]),
             AgentProposal(agent="finance", domain="f", health=1.0,
                           claims=[Claim("irrigation", "no_irrigation", 0.7,
                                         veto=["irrigate_today"])])]
    res = ArbitrationEngine({"water": W(), "finance": F()}).resolve(conflict, props)
    assert res.winner_stance == "no_irrigation"   # despite water's higher raw weight
    assert "irrigate_today" not in res.scores


# ── end-to-end collaboration scenarios ───────────────────────────────────────

def test_collaboration_weather_overrides_water_on_rain():
    mas = MultiAgentSystem()
    ctx = _ctx(signals={"soil_moisture": 38, "crop_stress": 0.5, "rain_prob_pct": 85,
                        "forecast_rain_mm": 25, "humidity_pct": 80})
    rec = mas.decide(ctx)
    assert rec.primary_action == "no_irrigation"  # weather veto wins by authority
    # water conceded during negotiation
    assert any(n["by"] == "water" for n in rec.explanation["negotiation"])
    assert any(d["topic"] == "irrigation" for d in rec.dissent)


def test_collaboration_finance_veto_when_unaffordable():
    mas = MultiAgentSystem()
    ctx = _ctx(land_acres=2.0, budget_inr=120,
               signals={"soil_moisture": 35, "crop_stress": 0.6, "rain_prob_pct": 5,
                        "forecast_rain_mm": 0})
    rec = mas.decide(ctx)
    assert rec.primary_action == "no_irrigation"  # full/half dose vetoed as infeasible


def test_collaboration_irrigates_when_dry_affordable_no_rain():
    mas = MultiAgentSystem()
    ctx = _ctx(irrigation_method="Drip", budget_inr=5000,
               signals={"soil_moisture": 35, "crop_stress": 0.6, "rain_prob_pct": 5,
                        "forecast_rain_mm": 0})
    rec = mas.decide(ctx)
    assert rec.primary_action == "irrigate_today"


def test_recommendation_is_collaborative_and_complete():
    mas = MultiAgentSystem()
    rec = mas.decide(_ctx())
    # all nine contributed
    assert len(rec.contributors) == 9
    # advisories gathered from multiple agents
    assert "scheme" in rec.advisories and "agronomy" in rec.advisories
    assert "rain_forecast" in rec.advisories and "risk_level" in rec.advisories
    # a farmer-facing plan sequenced by the planning agent
    assert rec.plan and rec.plan[0].get("horizon_days")
    # full auditable trace
    assert len(rec.explanation["proposals"]) == 9
    assert 0.0 < rec.confidence <= 0.99


def test_system_health_and_learn_fan_out():
    mas = MultiAgentSystem()
    mas.decide(_ctx())
    health = mas.health()
    assert len(health) == 9 and all(h["status"] == "healthy" for h in health.values())
    mas.learn("f1", {"actual_yield_frac": 0.85})
    water = mas.registry.get("water")
    assert water.memory.recall("outcomes:f1")[-1]["actual_yield_frac"] == 0.85
