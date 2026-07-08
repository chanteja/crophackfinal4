"""
agrilearn/memory/embeddings.py — deterministic context embedding.

We deliberately avoid an external embedding API: the embedding is a
weighted projection of the versioned feature vector. This keeps memory
fully offline (works on a rural single node), reproducible, and free —
while still supporting cosine k-NN retrieval over past situations.

The weights emphasise the agronomic drivers of an irrigation outcome
(moisture, stress, stage, rain, crop) so "similar situation" means
"similar decision context", not "similar latitude".
"""

from __future__ import annotations

from agrilearn.feature_store.registry import VECTOR_NAMES, assemble, vectorize

# Per-feature emphasis for retrieval. Names not listed default to 1.0.
_EMPHASIS = {
    "crop": 2.0, "growth_stage": 1.8, "soil_type": 1.3, "irrigation_method": 1.3,
    "crop_stress": 2.5, "soil_moisture": 2.0, "water_deficit": 1.8,
    "rain_prob_pct": 1.5, "forecast_rain_mm": 1.5, "disease_top_prob": 1.4,
    "days_since_planting": 1.2,
}


def _weight_for(vector_name: str) -> float:
    base = vector_name.split("=")[0]        # strip one-hot suffix
    return _EMPHASIS.get(base, 1.0)


_WEIGHTS = [_weight_for(n) for n in VECTOR_NAMES]


def embed_vector(vec: list[float]) -> list[float]:
    return [v * w for v, w in zip(vec, _WEIGHTS)]


def embed(state) -> list[float]:
    """FarmState → emphasis-weighted embedding vector."""
    return embed_vector(vectorize(assemble(state)))
