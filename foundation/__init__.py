"""
foundation/ — CropDoctor Agricultural Foundation Model (V26).

Replaces many disconnected per-domain models with ONE shared agricultural
representation. A single encoder maps any farm situation into a unified
embedding; lightweight per-domain *adapters* read that embedding to predict
across seven domains:

    Disease · Nutrition · Water · Climate · Yield · Market · Soil

Design (all requested pieces):
    schema.py     the unified agricultural input + vectoriser
    encoder.py    the embedding model — a shared representation trained by SGD
    pretrain.py   representation learning (multi-task + reconstruction) from the
                  causal SCM's self-consistent physics
    adapters.py   per-domain heads on the FROZEN embedding — add/swap/update
                  independently (the foundation-model value proposition)
    retrieval.py  nearest-neighbour retrieval in embedding space
    continual.py  continual improvement — online adapter updates from outcomes
    model.py      FoundationModel — encode · predict_all · retrieve · adapt
    service.py    composition root + integration with FarmState / twin / agrilearn

Dependency-light (numpy; sklearn optional), unit-testable with zero
infrastructure, and additive — no existing API changes. The shared embedding is
exposed as a feature that the rest of the platform (agrilearn, agents, causal)
can consume.
"""

__version__ = "26.0.0"
