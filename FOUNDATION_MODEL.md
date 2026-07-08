# FOUNDATION MODEL — CropDoctor V26 Agricultural Intelligence Layer

> Instead of many disconnected models, **one shared agricultural
> representation**. A single encoder maps any farm situation to a unified
> embedding; lightweight per-domain adapters read that embedding to serve all
> seven domains — Disease, Nutrition, Water, Climate, Yield, Market, Soil.

Fully additive: no V1–V25 API or behaviour changes. The embedding is exposed as
a feature the rest of the platform (agrilearn, agents, causal, twin) can consume.

---

## 1. Why a foundation model here

Before V26 each concern had its own logic path. A foundation model gives:

- **Shared representation** — one embedding that all domains read, so signals
  learned for one domain transfer to the others (irrigation that lowers water
  stress also lifts yield in the *same* latent geometry).
- **Add domains cheaply** — a new concern (e.g. "pest") is a small adapter on
  the frozen encoder; no re-pretraining, no touching other domains.
- **Retrieval** — because every farm shares an embedding space, "find similar
  farms and what happened to them" is one nearest-neighbour query.
- **Continual improvement** — adapters update online from outcomes with no
  cross-domain interference (the encoder is frozen).

---

## 2. Architecture

```
 FoundationInput (unified, all 7 domains)
        │  vectorize → x  (33-dim)
        ▼
 ┌───────────────────────── EMBEDDING MODEL (encoder) ─────────────────────────┐
 │  z = tanh(standardize(x)·W1 + b1)            shared representation (H-dim)    │
 │  trained by SGD to (a) predict every domain AND (b) reconstruct x            │
 └───────────────┬──────────────────────────────────────────────┬─────────────┘
      FROZEN after pretraining                                    │
        ▼                    ▼                    ▼               ▼
   disease adapter    water adapter   …   market adapter    retrieval index
   nutrition adapter  climate adapter     soil adapter      (kNN over z)
   yield adapter      + NEW domains added on the same z      outcome priors
        │                                                        │
        └──────────── multi-task prediction ◄── retrieval-augmented blend ──────┘
                                   │
                        continual improvement (online adapter updates)
```

| Deliverable | Module | What it is |
|---|---|---|
| **Embedding model** | `encoder.py` | numpy SGD encoder; `z = tanh(xs·W1+b1)` |
| **Representation learning** | `pretrain.py` | multi-task + reconstruction objective, labels from the causal SCM's self-consistent physics |
| **Multi-task prediction** | `model.py` | `predict_all` → all seven domains from one embedding |
| **Retrieval** | `retrieval.py` | cosine kNN in embedding space + outcome priors |
| **Adapters** | `adapters.py` | per-domain linear heads on the frozen `z`; add/refit/update independently |
| **Continual improvement** | `continual.py` | online SGD updates from outcomes + rolling error |

---

## 3. Representation learning from physics

The encoder is pretrained on a **self-consistent** multi-domain dataset: for
thousands of sampled farm situations the domain labels come from the **causal
SCM** (Water, Climate, Nutrition, Disease, Yield are its mechanistic outputs)
plus transparent Market and Soil functions. Because every label derives from one
coherent world model, the encoder learns a representation where the domains are
mutually consistent — something independently-trained models cannot achieve.

Held-out per-domain correlation (one shared encoder): disease 0.89, nutrition
1.00, water 0.93, climate 1.00, yield 0.91, market 0.99, soil 1.00.

---

## 4. APIs (`/api/v1/foundation/*`, additive)

| Method & path | Purpose |
|---|---|
| `GET  /info` | domains, embedding dim, adapter update counts |
| `POST /embed` | farm input → shared embedding |
| `POST /predict` | all seven domains at once |
| `POST /predict/{domain}` | a single domain |
| `POST /retrieve` | similar farms + their outcomes |
| `POST /augmented/{domain}` | model ⊕ retrieved-neighbour outcomes |
| `POST /observe` | continual improvement (feedback → online update) |
| `POST /{farm_id}/predict-from-twin` | all domains from the live V23 twin |

No new DB tables: the model is pretrained in-process and serialises to JSON via
`encoder.to_dict()` / `adapter.to_dict()` when persistence is wanted; the
retrieval memory is process-local (mirrors to pgvector at scale).

---

## 5. Integration (without breaking anything)

`FoundationService` maps a V20 `FarmState` or a V23 live `TwinState` onto the
unified `FoundationInput`, so one embedding and one multi-domain prediction are
available everywhere with **zero** changes to those subsystems. The embedding is
a drop-in richer feature for agrilearn, a fast multi-domain read for the agents,
and shares the causal SCM as its training signal — the layers reinforce rather
than duplicate each other.

---

## 6. Folder structure (new package)

```
foundation/
├── schema.py       unified FoundationInput + 7 domains + vectoriser
├── encoder.py      the embedding model (numpy SGD, multi-task + reconstruction)
├── pretrain.py     representation learning from the causal SCM
├── adapters.py     per-domain adapters on the frozen embedding
├── retrieval.py    kNN retrieval + outcome priors
├── continual.py    online continual improvement + rolling error
├── model.py        FoundationModel (encode · predict_all · retrieve · adapt)
├── service.py      composition root + FarmState/twin context builders
└── api/            routes.py

backend/app/api/v1/__init__.py   foundation router registered
tests/test_v26_foundation.py     11 tests
```

---

## 7. Guarantees, verified by tests (`test_v26_foundation.py`)

- **One representation, all domains** — a single pretrained encoder predicts all
  seven domains on held-out data (`test_pretrained_shared_representation_predicts_all_domains`).
- **Representation learning** — multi-task loss falls >5× and predictions
  correlate >0.9 (`test_encoder_learns_multitask_representation`).
- **Adapters on a frozen encoder** — a NEW domain is added and learned without
  changing the encoder (`test_new_domain_adapter_on_frozen_encoder`).
- **No cross-domain interference** — hammering the disease adapter leaves yield
  predictions bit-identical (`test_frozen_encoder_no_cross_domain_interference`).
- **Retrieval** — kNN in embedding space + outcome-augmented prediction
  (`test_embedding_retrieval_and_outcome_prior`).
- **Continual improvement** — a cold adapter's online error falls >40%
  (`test_continual_improvement_reduces_error`).
- **No regression** — V20–V26 = **121/121 passing**.

Run: `pytest tests/test_v26_foundation.py -q`
