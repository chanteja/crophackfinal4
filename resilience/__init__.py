"""
resilience/ — CropDoctor Mission-Critical Resilience Layer (V32).

Assume every service can fail at any time. This layer wraps every subsystem so a
failure — slow, erroring, timing out, or completely down — never prevents a
farmer from receiving a useful recommendation.

Per-subsystem primitives: health monitoring, circuit breakers, retries, timeout
handling, fallback routing, graceful degradation, backup models, offline mode, a
cache hierarchy, disaster recovery, health scoring, automatic failover, recovery
orchestration, chaos testing, and observability.

Every engine exposes the SAME envelope:
    HealthStatus · Confidence · Latency · Version · FallbackStatus · RecoveryStatus

The ``DecisionOrchestrator`` composes resilient engines with graceful degradation
and ALWAYS returns the best recommendation available — down to a safe agronomic
default if every intelligent subsystem is down. No single service is a single
point of failure.

Modules:
    contracts.py       EngineEnvelope + the six status types
    health.py          health scoring
    circuit_breaker.py  closed / open / half-open breaker
    retry.py · timeout.py   retries, backoff, deadlines
    cache.py           L1/L2/L3 cache hierarchy (last-known-good)
    fallback.py        primary → backup → cached → static routing
    offline.py         offline mode
    resilient_engine.py  wraps any callable → always returns an envelope
    failover.py        replica failover + recovery
    orchestrator.py    the Decision Orchestrator (always answers)
    disaster_recovery.py  snapshot / restore, RTO/RPO
    chaos.py           fault injection + scenarios
    observability.py   metrics per engine
    registry.py        fleet health + recovery orchestration
    service.py         composition root
"""

__version__ = "32.0.0"
