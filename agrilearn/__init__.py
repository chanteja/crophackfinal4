"""
platform/ — CropDoctor Learning Platform (V21).

This package turns the V20 *decision intelligence* system (static priors,
one-shot optimisation) into a *learning platform* whose intelligence
compounds with every farmer, every recommendation, and every outcome.

The moat is a data flywheel, not an algorithm:

    recommendation ─► feature snapshot ─► decision memory
          ▲                                     │
          │                                     ▼
    learned params ◄─ outcome intelligence ◄─ observed outcome
    (KG, bandit, calibration, trust)            (yield / disease / rain)

Every subsystem here is *pure logic with an injected repository* — exactly the
V20 pattern — so the whole flywheel is unit-testable without a database, and
production simply swaps the in-memory repository for the Postgres one.

Subsystems
----------
- feature_store/     point-in-time feature vectors for every decision
- memory/            retrieval of similar past decisions + their outcomes
- params/            versioned learned parameters that REPLACE static constants
- policy/            contextual bandit that learns which action wins where
- knowledge_graph/   agronomic graph whose edge weights are learned from reality
- outcome/           credit assignment: turn one outcome into many updates
- recommender/       evolving engine that fuses all of the above
- repositories/      storage protocol + in-memory + Postgres adapters
"""

__version__ = "21.0.0"
