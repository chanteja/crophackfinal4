# CHANGES V26 — Agricultural Foundation Model

Replaces many disconnected per-domain models with **one shared agricultural
representation**: a single encoder + per-domain adapters serving Disease,
Nutrition, Water, Climate, Yield, Market and Soil. Fully additive; no existing
API changed. See `FOUNDATION_MODEL.md`.

## New package `foundation/`
- **schema.py** — unified `FoundationInput` across 7 domains + fixed vectoriser.
- **encoder.py** — the embedding model: numpy SGD encoder trained multi-task +
  reconstruction (representation learning); serialises to JSON.
- **pretrain.py** — pretraining on a self-consistent dataset whose labels come
  from the causal SCM (physics) + transparent market/soil functions.
- **adapters.py** — per-domain linear heads on the FROZEN embedding; warm-started
  from the encoder, refit or updated independently; new domains added cheaply.
- **retrieval.py** — cosine kNN in embedding space + similarity-weighted outcome priors.
- **continual.py** — online adapter updates from outcomes + rolling error (no
  cross-domain interference).
- **model.py** — `FoundationModel`: embed · predict_all · retrieve ·
  predict_augmented · register/fit adapter · observe.
- **service.py** — composition root + `FarmState`/`TwinState` context builders
  (integration with no subsystem changes).

## APIs (additive) — `/api/v1/foundation`
`info`, `embed`, `predict`, `predict/{domain}`, `retrieve`, `augmented/{domain}`,
`observe`, `{farm_id}/predict-from-twin`.

No new DB tables — the model pretrains in-process and serialises to JSON on demand.

## Tests
`tests/test_v26_foundation.py` — 11 tests (multi-task representation learning,
shared-encoder transfer across all 7 domains, adapters on a frozen encoder, no
cross-domain interference, retrieval + augmentation, continual improvement). Full
suite: **121/121 passing**.
