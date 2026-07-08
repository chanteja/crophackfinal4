# CHANGES V28 — Network Intelligence

Adds a collective-intelligence layer: every farmer's anonymized signal improves
regional intelligence that flows back to everyone. Fully additive; no existing
API changed. Privacy is enforced structurally at ingest and release. See
`NETWORK_INTELLIGENCE.md`.

## New package `network/`
- **privacy.py** — anonymized tokens (salted one-way hash), spatial cloaking
  (grid cells), k-anonymity gate, Laplace differential privacy.
- **contributions.py** — the no-PII contribution record (id/GPS never stored).
- **aggregation.py** — privacy-preserving spatial-temporal aggregation.
- **crop_intel.py** — regional crop intelligence (privacy-gated).
- **outbreak.py** — regional outbreak detection (spatial-temporal spike test).
- **propagation.py** — disease propagation prediction (spatial diffusion).
- **collaborative.py** — collaborative peer-outcome recommendations.
- **diffusion.py** — knowledge diffusion across the region graph.
- **service.py** — `NetworkIntelligence`: contribute → aggregates → regional
  intelligence; adapters `report_disease` / `report_action_outcome`.

## Database (`alembic upgrade head` → migration 014)
New tables: `network_contributions` (ANONYMIZED — token + coarse cell only, never
identity), `outbreak_events`, `network_knowledge`.

## APIs (additive) — `/api/v1/network`
`contribute`, `intelligence`, `outbreaks/detect`, `outbreaks`, `recommend`,
`diffuse`, `knowledge`, `stats`.

## Scheduler
Celery beat task `network_surveillance` (hourly): scan crops for outbreaks,
diffuse alerts to at-risk cells, diffuse validated practices.

## Tests
`tests/test_v28_network.py` — 15 tests (anonymization/cloaking, k-anonymity, DP,
outbreak detection, propagation, collaborative recs + region widening, practice/
alert diffusion, and the every-farmer-improves network effect). Full suite:
**149/149 passing**.
