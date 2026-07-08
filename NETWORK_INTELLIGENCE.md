# NETWORK INTELLIGENCE — CropDoctor V28

> Every farmer improves the platform. Each anonymized signal sharpens the
> regional intelligence that flows back to *everyone* — outbreak alerts, crop
> intelligence, peer recommendations, diffused know-how. More farmers ⇒ better
> for all of them. Privacy is structural, not optional.

Fully additive: no V1–V27 API or behaviour changes.

---

## 1. The collective flywheel

```
   farmer signal ──anonymize + spatially cloak──► anonymized contribution
        ▲                                                   │
        │                                                   ▼
   regional intelligence ◄── aggregate (k-anonymity + DP) ──┤
   flows back to EVERY                                       ├─► outbreak detection
   farmer in the cell:                                       ├─► propagation prediction
   • crop intelligence                                       ├─► collaborative recs
   • outbreak alerts                                         └─► knowledge diffusion
   • peer recommendations                                              │
   • inherited knowledge  ◄──────────── diffuse to neighbours ─────────┘
```

Proven by `test_every_farmer_improves_the_platform`: with 2 farmers a region is
privacy-suppressed (no usable signal); as more join, intelligence *unlocks* for
everyone and the peer recommendation becomes decisive.

---

## 2. Privacy is the ingest boundary

| Defence | Where | Effect |
|---|---|---|
| **Anonymized tokens** | `privacy.anon_token` | farmer id → salted one-way hash (stable for counting distinct farmers, irreversible) |
| **Spatial cloaking** | `privacy.geocell` | precise GPS → ~25 km grid cell before storage |
| **k-anonymity** | `privacy.release_*` | a figure is released only if ≥ k=5 distinct contributors back it |
| **Differential privacy** | `privacy.laplace` | released counts/means carry calibrated Laplace noise |

The database (`network_contributions`) stores only `(token, cell, crop, signal,
value, payload)` — **never** a farmer id or precise coordinate. No individual is
recoverable from the network layer.

---

## 3. Components

| Deliverable | Module | What it does |
|---|---|---|
| **Anonymized intelligence aggregation** | `aggregation.py` | spatial-temporal roll-ups over distinct tokens, k-anon + DP gated |
| **Regional crop intelligence** | `crop_intel.py` | per-cell crop snapshot: active farmers, stress, yield outlook, diseases, top practices |
| **Regional outbreak detection** | `outbreak.py` | spatial-temporal spike test (recent vs baseline rate), ≥ k reporters to declare |
| **Disease propagation prediction** | `propagation.py` | spatial diffusion to neighbours: distance decay × severity × weather conduciveness × host susceptibility, with ETA |
| **Collaborative recommendations** | `collaborative.py` | peer action→outcome means (k-anon, DP); widens cell→region when sparse |
| **Knowledge diffusion** | `diffusion.py` | validated practices + outbreak alerts spread across the region graph |
| **Privacy-preserving aggregation** | `privacy.py` | tokens, cloaking, k-anonymity, Laplace DP |

---

## 4. APIs (`/api/v1/network/*`, additive)

| Method & path | Purpose |
|---|---|
| `POST /contribute` | a farmer contributes an anonymized signal (returns only a receipt) |
| `POST /intelligence` | regional intelligence back to a farmer (crop intel + outbreaks + peers + inherited knowledge) |
| `POST /outbreaks/detect` | run outbreak surveillance for a crop + diffuse alerts |
| `GET  /outbreaks` | detected regional outbreaks |
| `POST /recommend` | collaborative peer recommendation |
| `POST /diffuse` | diffuse validated practices |
| `GET  /knowledge?lat=&lng=` | what the network has diffused into a region |
| `GET  /stats` | network coverage (contributors, cells, outbreaks, knowledge) |

Persistence: migration `014` adds `network_contributions` (anonymized),
`outbreak_events`, `network_knowledge`. Hourly Celery task `network_surveillance`
scans every crop for outbreaks, diffuses alerts to predicted at-risk cells, and
diffuses validated practices.

Integration (additive): `report_disease` / `report_action_outcome` let existing
pipelines feed the network from decisions/outcomes without any subsystem change.

---

## 5. Folder structure (new package)

```
network/
├── privacy.py          tokens · spatial cloaking · k-anonymity · Laplace DP
├── contributions.py    the no-PII contribution record
├── repository.py       protocol + in-memory backend
├── aggregation.py      privacy-preserving spatial-temporal aggregation
├── crop_intel.py       regional crop intelligence
├── outbreak.py         regional outbreak detection
├── propagation.py      disease propagation prediction
├── collaborative.py    collaborative (peer-outcome) recommendations
├── diffusion.py        knowledge diffusion across the region graph
├── service.py          NetworkIntelligence composition root
└── api/                deps.py · routes.py

backend/app/
├── models/models.py                            + 3 anonymized ORM models
├── alembic/versions/014_v28_network_intelligence.py
└── workers/tasks.py                            + network_surveillance beat task

tests/test_v28_network.py                        15 tests
```

---

## 6. Guarantees, verified by tests (`test_v28_network.py`)

- **Anonymization + cloaking** — id → irreversible token; nearby GPS → same cell;
  contributions carry no identity (`test_anonymization_*`, `test_contribution_carries_no_identity`).
- **k-anonymity** — small groups suppressed everywhere (`test_k_anonymity_*`,
  `test_aggregation_respects_k_anonymity`, `test_outbreak_not_declared_below_k`).
- **Differential privacy** — releases are noised yet ~unbiased (`test_differential_privacy_adds_noise`).
- **Outbreak detection** — spike over baseline flagged with confidence
  (`test_outbreak_detected_on_spike_above_baseline`).
- **Propagation** — neighbour risk decays with distance, respects weather + hosts
  (`test_propagation_predicts_neighbor_risk_decaying_with_distance`).
- **Collaborative recs** — best peer action, widening cell→region when sparse
  (`test_collaborative_*`).
- **Knowledge diffusion** — validated practices and outbreak alerts reach
  neighbours (`test_practice_diffuses_*`, `test_outbreak_alert_diffuses_*`).
- **Network effect** — more farmers unlock intelligence for all
  (`test_every_farmer_improves_the_platform`).
- **No regression** — V20–V28 = **149/149 passing**.

Run: `pytest tests/test_v28_network.py -q`
