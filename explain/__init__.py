"""
explain/ — CropDoctor Explanation Layer (V30).

Every recommendation must explain itself — and the explanation must OUTLIVE the
model that produced it. The design principle is a stable, versioned *explanation
contract* that is completely decoupled from any model's internals:

    model output ──(adapter)──► Explanation (stable schema) ──► store · render · consume

Swapping the underlying model (V20 optimiser → multi-agent → causal → a future
model) means writing a new *adapter*; the schema, the stored records, the
renderers and every downstream consumer are unchanged. A stored Explanation is a
self-contained record (schema_version + model provenance + all fields), so it
stays valid and renderable forever, even after its model is retired.

Every explanation carries: confidence, uncertainty, evidence, a reasoning graph,
alternative actions, risk, expected gain / cost / yield, citations, and a
decision trace.

Components:
    schema.py         the versioned Explanation contract
    validate.py       contract validation
    registry.py       schema versioning + forward migration
    reasoning_graph.py model-agnostic reasoning DAG
    citations.py      canonical agronomic source registry
    builder.py        fluent ExplanationBuilder (any model uses this)
    adapters/         model → Explanation translators (the replacement seam)
    render.py         Explanation → Markdown / HTML
    store.py          self-contained explanation records
    service.py        ExplanationService composition root
"""

__version__ = "30.0.0"
SCHEMA_VERSION = "1.0"
