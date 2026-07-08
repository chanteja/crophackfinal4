# EXPLANATION LAYER — CropDoctor V30

> Every recommendation explains itself — and the explanation **survives model
> replacement**. Explanations conform to a stable, versioned contract that is
> completely decoupled from any model's internals. Swap the model, keep the
> explanations.

Fully additive: no V1–V29 API or behaviour changes.

---

## 1. The core idea: a contract, not a model artifact

```
   model output ──(adapter)──► Explanation (stable schema) ──► validate · store · render · consume
      (V20 / agents /            self-contained,                 depend on the SCHEMA,
       causal / future)          versioned, self-describing       never on the model
```

- Consumers (UI, reports, auditors) read the **schema**, never a model's output.
- Each model gets a small **adapter** that translates its native output into the
  contract. Replacing a model = new adapter; everything else is untouched.
- A stored explanation is a **self-contained record** (schema_version + model
  provenance + every field), so it stays valid and renderable forever — even
  after its model is retired.
- Schema evolution is handled by **forward migration**: old records upgrade to
  the current version on read.

Proven by tests: two different models emit an identical-shaped contract a single
consumer reads the same way; a stored explanation from model A stays valid and
renders after the platform switches to model B; a legacy `0.9` record migrates to
`1.0` and validates.

---

## 2. Every required element (the contract)

| Element | Field | Notes |
|---|---|---|
| **Confidence score** | `confidence.score` (+ `method`, `calibrated`) | [0,1] |
| **Uncertainty** | `uncertainty.interval`, `sigma`, `sources` | outcome interval |
| **Evidence** | `evidence[]` (statement, contribution, citation_ids) | signed factor effects |
| **Reasoning graph** | `reasoning_graph` (nodes + weighted edges) | inputs→factors→action→outcome |
| **Alternative actions** | `alternatives[]` (with `why_not`) | what else was considered |
| **Risk** | `risk` (level, score, downside_p10, factors) | — |
| **Expected gain** | `expected.gain` | currency |
| **Expected cost** | `expected.cost` | currency |
| **Expected yield** | `expected.yield_frac` | — |
| **Citations** | `citations[]` (stable ids → sources) | FAO-56, FAO-33, SCM, KG… |
| **Decision trace** | `trace[]` (ordered component steps) | how the decision was reached |

Plus provenance: `schema_version`, `model_name`, `model_version`, `explanation_id`,
`decision_id`, `created_at`.

---

## 3. Components

| Module | Role |
|---|---|
| `schema.py` | the versioned Explanation contract (plain, serialisable) |
| `validate.py` | contract validation (fields, ranges, citation integrity) |
| `registry.py` | schema versioning + forward migration |
| `reasoning_graph.py` | model-agnostic reasoning DAG + critical path |
| `citations.py` | canonical source registry (stable ids) |
| `builder.py` | fluent `ExplanationBuilder` (single construction path) |
| `adapters/` | `decision` · `causal` · `agents` · `generic` → the contract |
| `render.py` | Explanation → Markdown / HTML |
| `store.py` | self-contained records; migrate-on-read |
| `service.py` | `ExplanationService.explain(output, model_kind=…)` |

The `generic` adapter is the universal fallback: any model exposing an action +
confidence gets a valid explanation, so nothing is ever unexplainable.

---

## 4. APIs (`/api/v1/explain/*`, additive)

| Method & path | Purpose |
|---|---|
| `GET  /schema` | current schema version, required fields, available adapters |
| `POST /explain` | `{model_kind, model_output}` → a conformant Explanation |
| `POST /validate` | validate any explanation against the contract |
| `GET  /explanation/{id}` | fetch a stored explanation (migrated to current schema) |
| `GET  /explanation/{id}/render?format=md\|html` | human-readable render |

Persistence: migration `015` adds `explanation_records` — each row a full
serialised Explanation, model-independent by construction.

---

## 5. Folder structure (new package)

```
explain/
├── schema.py           the stable Explanation contract
├── validate.py         contract validation
├── registry.py         schema versioning + forward migration
├── reasoning_graph.py  reasoning DAG builder + critical path
├── citations.py        canonical source registry
├── builder.py          fluent ExplanationBuilder
├── adapters/           decision · causal · agents · generic (the replacement seam)
├── render.py           Markdown / HTML renderers
├── store.py            self-contained records (migrate-on-read)
├── service.py          ExplanationService
└── api/                routes.py

backend/app/
├── models/models.py                            + ExplanationRecord
├── alembic/versions/015_v30_explanation_records.py
└── api/v1/__init__.py                          explain router registered

tests/test_v30_explain.py                        12 tests
```

---

## 6. Guarantees, verified by tests (`test_v30_explain.py`)

- **Every element present** — confidence, uncertainty, evidence, reasoning graph,
  alternatives, risk, expected gain/cost/yield, citations, trace
  (`test_all_required_elements_present`).
- **Validation** — bad confidence and dangling citations rejected
  (`test_validation_catches_violations`).
- **All models → one contract** — decision/agents/causal/generic all valid
  (`test_all_adapters_produce_valid_contract`).
- **Survives model replacement** — different models, same consumer view; a stored
  explanation stays valid + renders after the model is swapped
  (`test_different_models_same_contract_same_consumer`,
  `test_stored_explanation_survives_model_swap`).
- **Schema migration** — a legacy `0.9` record migrates forward and validates
  (`test_old_schema_version_migrates_forward`).
- **Renders fully** — all sections in Markdown/HTML (`test_render_*`).
- **No regression** — V20–V30 = **174/174 passing**.

Run: `pytest tests/test_v30_explain.py -q`
