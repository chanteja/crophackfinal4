"""
twin/ — CropDoctor Real-Time Digital Twin (V23).

Replaces the batch Monte-Carlo twin (a one-shot simulation run at decision time)
with a *living* per-farm model that stays continuously synchronised with seven
real-world signal streams:

    weather · satellite imagery (NDVI) · soil sensors · market prices ·
    farmer actions · irrigation history · disease progression

Design pillars (each a subpackage):

    events.py      typed TwinEvent + 7 source kinds
    state.py       live multi-channel TwinState (value ± σ, provenance, freshness)
    bus.py         streaming event bus (in-memory + Redis Streams)
    sync/          event-driven state synchronisation + physics re-derivation
    temporal/      bitemporal store (valid-time × transaction-time) + as-of queries
    timeline/      forward prediction timeline
    replay/        historical + counterfactual scenario replay
    simulation/    Monte-Carlo future simulation seeded from the LIVE state
    service.py     DigitalTwin composition root

Everything is pure logic over injected stores (the project convention), so the
whole twin is unit-testable with zero infrastructure, and production swaps the
in-memory store/bus for Postgres + Redis with no change to the domain logic.
It reuses intelligence.physics / intelligence.observation / intelligence.simulation
rather than re-deriving them.
"""

__version__ = "23.0.0"
