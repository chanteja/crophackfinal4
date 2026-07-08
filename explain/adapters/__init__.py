"""
Model → Explanation adapters — the model-replacement seam.

Each adapter reads one model's NATIVE output and emits the SAME stable
Explanation contract. Replacing a model means adding/selecting an adapter; the
schema, store, validation and renderers never change. ``ADAPTERS`` maps a model
kind to its adapter so callers dispatch by name.
"""
from explain.adapters.decision_adapter import from_decision
from explain.adapters.causal_adapter import from_causal
from explain.adapters.agents_adapter import from_agents
from explain.adapters.generic_adapter import from_generic

ADAPTERS = {
    "decision": from_decision,     # V20 decision engine
    "causal": from_causal,         # V25 causal engine
    "agents": from_agents,         # V24 multi-agent society
    "generic": from_generic,       # any model (fallback)
}

__all__ = ["from_decision", "from_causal", "from_agents", "from_generic", "ADAPTERS"]
