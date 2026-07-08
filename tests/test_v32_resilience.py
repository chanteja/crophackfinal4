"""
tests/test_v32_resilience.py — V32 Mission-Critical Resilience test suite.

Pure-logic, no DB / no network. Proves every subsystem primitive and — the
headline guarantee — that the Decision Orchestrator ALWAYS returns a usable
recommendation, even when every intelligent subsystem is down. No single service
is a single point of failure.

Run: pytest tests/test_v32_resilience.py -q
"""

import random
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from resilience.cache import CacheHierarchy
from resilience.chaos import ChaosMonkey, Fault, Scenario, default_scenarios, inject
from resilience.circuit_breaker import CircuitBreaker, CircuitState
from resilience.contracts import (EngineEnvelope, FallbackStatus, HealthStatus,
                                  RecoveryStatus)
from resilience.disaster_recovery import DisasterRecovery
from resilience.fallback import FallbackChain
from resilience.health import HealthMonitor
from resilience.offline import OfflineMode
from resilience.orchestrator import (DecisionOrchestrator, build_static_source,
                                     safe_agronomic_default)
from resilience.registry import ResilienceRegistry
from resilience.resilient_engine import ResilientEngine
from resilience.retry import retry, backoff_delay
from resilience.timeout import call_with_timeout


# ── envelope contract (the six fields) ───────────────────────────────────────

def test_envelope_exposes_all_six_fields():
    e = EngineEnvelope(engine="x", result={"a": 1}, confidence=0.8, latency_ms=10,
                       version="1.0")
    d = e.to_dict()
    for f in ("health_status", "confidence", "latency_ms", "version",
              "fallback_status", "recovery_status"):
        assert f in d
    assert e.usable


# ── primitives ───────────────────────────────────────────────────────────────

def test_health_scoring_degrades():
    hm = HealthMonitor()
    for _ in range(5):
        hm.record(ok=True, latency_ms=20)
    assert hm.status() == HealthStatus.HEALTHY
    for _ in range(4):
        hm.record(ok=False, latency_ms=20)
    assert hm.status() == HealthStatus.UNHEALTHY


def test_circuit_breaker_opens_and_recovers():
    t = [0.0]
    cb = CircuitBreaker(failure_threshold=3, reset_timeout=10, clock=lambda: t[0])
    for _ in range(3):
        cb.record_failure()
    assert cb.state == CircuitState.OPEN and not cb.allow()
    t[0] += 10
    assert cb.state == CircuitState.HALF_OPEN and cb.allow()   # probe admitted
    cb.record_success()
    assert cb.state == CircuitState.CLOSED


def test_retry_recovers_from_transient():
    n = [0]
    def flaky():
        n[0] += 1
        if n[0] < 3:
            raise ValueError("blip")
        return "ok"
    assert retry(flaky, retries=3) == "ok"
    assert backoff_delay(3, base=0.1) > 0


def test_timeout_enforced():
    with pytest.raises(TimeoutError):
        call_with_timeout(lambda: time.sleep(0.3), 0.05)
    assert call_with_timeout(lambda: "fast", 1.0) == "fast"


def test_cache_hierarchy_and_stale_last_known_good():
    t = [1000.0]
    c = CacheHierarchy(l1_ttl=10, l2_ttl=100, clock=lambda: t[0])
    c.set("k", {"v": 1})
    assert c.get("k").tier == "L1"
    t[0] += 50
    assert c.get("k").tier == "L2"           # L1 expired, L2 fresh
    t[0] += 1000
    assert c.get("k") is None                # all fresh windows expired
    stale = c.get("k", allow_stale=True)
    assert stale.tier == "L3" and stale.stale and stale.value["v"] == 1


def test_offline_mode_gates_network_providers():
    off = OfflineMode()
    assert off.allows(requires_network=True)
    off.force(True)
    assert not off.allows(requires_network=True) and off.allows(requires_network=False)


# ── resilient engine ─────────────────────────────────────────────────────────

def _engine(name, primary, *, with_fallback=True, with_static=False, ft=2):
    chain = FallbackChain(name, version="1.0").primary(name, primary)
    if with_fallback:
        chain.fallback(f"{name}_fb", lambda ctx: {"action": "irrigate_half", "confidence": 0.7})
    if with_static:
        chain.static("static", safe_agronomic_default)
    return ResilientEngine(chain, failure_threshold=ft, retries=0)


def test_resilient_engine_falls_back_on_primary_failure():
    def down(ctx):
        raise ConnectionError("down")
    e = _engine("dec", down)
    env = e.call("k", {"stage": "mid"})
    assert env.usable and env.fallback_status == FallbackStatus.FALLBACK
    assert env.degraded and env.health_status == HealthStatus.DEGRADED


def test_resilient_engine_circuit_opens_and_recovery_status():
    def down(ctx):
        raise ConnectionError("down")
    e = _engine("dec", down, with_fallback=False, with_static=True, ft=2)
    for _ in range(3):
        e.call("k", {"stage": "mid"})
    env = e.call("k", {"stage": "mid"})
    assert env.recovery_status == RecoveryStatus.CIRCUIT_OPEN
    assert env.usable                          # static still answers


def test_resilient_engine_offline_uses_local_static():
    def down(ctx):
        raise ConnectionError("down")
    e = _engine("dec", down, with_fallback=False, with_static=True)
    e.offline.force(True)
    env = e.call("k", {"stage": "mid", "soil_moisture": 30})
    assert env.usable and env.fallback_status == FallbackStatus.STATIC
    assert env.health_status == HealthStatus.OFFLINE


def test_resilient_engine_never_raises_and_always_returns_envelope():
    def boom(ctx):
        raise RuntimeError("boom")
    e = _engine("dec", boom, with_fallback=False, with_static=False)   # nothing works
    env = e.call("fresh-key", {})
    assert isinstance(env, EngineEnvelope)     # returned, not raised
    assert env.fallback_status == FallbackStatus.NONE and not env.usable


# ── the Decision Orchestrator: ALWAYS answers ────────────────────────────────

def _sources(all_down=False, n_down=0):
    def good(name, conf):
        return lambda ctx: {"action": "irrigate_today", "confidence": conf, "by": name}
    def down(ctx):
        raise ConnectionError("down")
    fns = [("multi_agent", good("multi_agent", 0.85)),
           ("causal", good("causal", 0.78)),
           ("optimizer", good("optimizer", 0.80))]
    if all_down:
        fns = [(n, down) for n, _ in fns]
    else:
        for i in range(n_down):
            fns[i] = (fns[i][0], down)
    srcs = [ResilientEngine(FallbackChain(n, version="1").primary(n, f),
                            failure_threshold=2, retries=0) for n, f in fns]
    srcs.append(build_static_source())
    return srcs


def test_orchestrator_uses_best_source_when_healthy():
    orch = DecisionOrchestrator(_sources())
    d = orch.decide({"farm_id": "f1", "soil_moisture": 38, "stage": "mid"})
    assert d.source == "multi_agent" and d.resilience_level == "full" and not d.degraded


def test_orchestrator_degrades_when_top_source_down():
    orch = DecisionOrchestrator(_sources(n_down=1))
    d = orch.decide({"farm_id": "f1", "soil_moisture": 38, "stage": "mid"})
    assert d.usable and d.source == "causal"     # failed over to #2


def test_orchestrator_survives_total_intelligence_outage():
    orch = DecisionOrchestrator(_sources(all_down=True))
    d = orch.decide({"farm_id": "unique-key", "soil_moisture": 30, "stage": "mid"})
    assert d.usable                               # STILL returns a recommendation
    assert d.source == "safe_agronomic_default"   # the static net
    assert d.recommendation["action"] in ("irrigate_today", "no_irrigation",
                                          "irrigate_light_if_dry")


def test_no_single_source_is_a_spof():
    """Kill each source in turn — a recommendation is always returned."""
    base = _sources()
    for i in range(len(base) - 1):               # each intelligent source
        srcs = _sources()
        srcs[i].chain.providers[0].fn = lambda ctx: (_ for _ in ()).throw(ConnectionError())
        d = DecisionOrchestrator(srcs).decide(
            {"farm_id": f"k{i}", "soil_moisture": 38, "stage": "mid"})
        assert d.usable and d.recommendation is not None


# ── chaos engineering ────────────────────────────────────────────────────────

def test_chaos_suite_all_scenarios_survive():
    srcs = _sources()
    orch = DecisionOrchestrator(srcs)
    monkey = ChaosMonkey(srcs, rng=random.Random(0))
    suite = monkey.run_suite(orch, default_scenarios(),
                             {"farm_id": "chaos", "soil_moisture": 38, "stage": "mid"})
    assert suite["all_survived"] and suite["survived"] == suite["total"]


def test_chaos_restores_providers_after_run():
    srcs = _sources()
    orig = srcs[0].chain.providers[0].fn
    monkey = ChaosMonkey(srcs)
    monkey.run(DecisionOrchestrator(srcs),
               Scenario("s", ["multi_agent"], Fault("error")),
               {"farm_id": "x"})
    assert srcs[0].chain.providers[0].fn is orig   # cleaned up


# ── disaster recovery ────────────────────────────────────────────────────────

def test_disaster_recovery_snapshot_restore_rpo():
    t = [1000.0]
    dr = DisasterRecovery(clock=lambda: t[0])
    state = {"x": 1}
    dr.snapshot(lambda: dict(state), label="nightly")
    t[0] += 120
    assert dr.rpo_seconds() == 120
    restored = {}
    res = dr.restore(lambda data: restored.update(data))
    assert res["restored"] and restored == {"x": 1}


# ── registry / fleet health / recovery ───────────────────────────────────────

def test_registry_fleet_health_and_recovery():
    reg = ResilienceRegistry()
    srcs = _sources(n_down=2)
    for s in srcs:
        reg.register(s)
    orch = DecisionOrchestrator(srcs)
    for _ in range(4):                            # generate failures → open circuits
        orch.decide({"farm_id": "k", "soil_moisture": 38, "stage": "mid"})
    fh = reg.fleet_health()
    assert fh["status"] in ("healthy", "degraded", "critical")
    assert "platform_health_score" in fh
    rec = reg.run_recovery()
    assert "probed" in rec
