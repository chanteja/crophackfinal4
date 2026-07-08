# CHANGES V30 — Explanation Layer

Every recommendation now explains itself through a stable, versioned contract
that **survives model replacement**. Fully additive; no existing API changed.
See `EXPLAINABILITY.md`.

## New package `explain/`
- **schema.py** — the versioned Explanation contract: confidence, uncertainty,
  evidence, reasoning graph, alternatives, risk, expected gain/cost/yield,
  citations, decision trace + model provenance. Self-contained + serialisable.
- **validate.py** — contract validation (fields, ranges, citation integrity).
- **registry.py** — schema versioning + forward migration (old records upgrade
  on read).
- **reasoning_graph.py** — model-agnostic reasoning DAG + critical path.
- **citations.py** — canonical source registry with stable ids (FAO-56/33, SCM,
  KG, PlantVillage, regional network, policy…).
- **builder.py** — fluent `ExplanationBuilder` (single construction path).
- **adapters/** — `decision`, `causal`, `agents`, `generic` translate each
  model's native output into the SAME contract (the model-replacement seam).
- **render.py** — Markdown / HTML renderers.
- **store.py** — self-contained explanation records; migrate-on-read.
- **service.py** — `ExplanationService.explain(output, model_kind=…)`.

## Database (`alembic upgrade head` → migration 015)
New table `explanation_records` — each row a full serialised, model-independent
Explanation.

## APIs (additive) — `/api/v1/explain`
`schema`, `explain`, `validate`, `explanation/{id}`, `explanation/{id}/render`.

## Tests
`tests/test_v30_explain.py` — 12 tests including the headline model-replacement
invariance (different models → same contract; stored explanation survives a model
swap) and forward schema migration. Full suite: **174/174 passing**.
