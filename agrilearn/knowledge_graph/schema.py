"""
agrilearn/knowledge_graph/schema.py — node/edge vocabulary + seed graph.

Typed node ids are ``"<type>:<name>"``. The seed graph encodes textbook
agronomy (crop→disease susceptibility, disease→weather aggravation). Seeds are
low-confidence priors (n_observations=0); learned evidence from real outcomes
progressively dominates them. Nothing here is a black box — every edge is
inspectable and attributable.
"""

from __future__ import annotations

from enum import Enum


class Rel(str, Enum):
    SUSCEPTIBLE_TO = "susceptible_to"      # crop → disease
    AGGRAVATED_BY = "aggravated_by"        # disease → weather_regime
    TREATED_BY = "treated_by"              # disease → treatment
    OBSERVED_IN = "observed_in"            # disease → region
    CO_OCCURS = "co_occurs"                # disease ↔ disease
    EFFECTIVE_FOR = "effective_for"        # action → context (crop|stage)


def crop(x: str) -> str: return f"crop:{x}"
def disease(x: str) -> str: return f"disease:{x}"
def region(x: str) -> str: return f"region:{x}"
def action(x: str) -> str: return f"action:{x}"
def stage(x: str) -> str: return f"stage:{x}"
def treatment(x: str) -> str: return f"treatment:{x}"
def weather_regime(x: str) -> str: return f"weather_regime:{x}"


# (source, relation, target, seed_weight)
SEED_EDGES: list[tuple[str, str, str, float]] = [
    (crop("Rice"), Rel.SUSCEPTIBLE_TO, disease("Blast"), 0.6),
    (crop("Rice"), Rel.SUSCEPTIBLE_TO, disease("Bacterial Leaf Blight"), 0.4),
    (crop("Wheat"), Rel.SUSCEPTIBLE_TO, disease("Rust"), 0.5),
    (crop("Tomato"), Rel.SUSCEPTIBLE_TO, disease("Late Blight"), 0.6),
    (crop("Tomato"), Rel.SUSCEPTIBLE_TO, disease("Early Blight"), 0.5),
    (crop("Potato"), Rel.SUSCEPTIBLE_TO, disease("Late Blight"), 0.6),
    (crop("Cotton"), Rel.SUSCEPTIBLE_TO, disease("Bacterial Blight"), 0.4),
    (disease("Late Blight"), Rel.AGGRAVATED_BY, weather_regime("cool_humid"), 0.7),
    (disease("Blast"), Rel.AGGRAVATED_BY, weather_regime("warm_humid"), 0.6),
    (disease("Rust"), Rel.AGGRAVATED_BY, weather_regime("warm_humid"), 0.5),
    (disease("Late Blight"), Rel.TREATED_BY, treatment("Mancozeb"), 0.6),
    (disease("Blast"), Rel.TREATED_BY, treatment("Tricyclazole"), 0.6),
    (disease("Early Blight"), Rel.TREATED_BY, treatment("Chlorothalonil"), 0.5),
]
