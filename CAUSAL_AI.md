# CAUSAL AI — CropDoctor V25

> The predictive engines (V20–V24) answer *"what will happen?"*. V25 adds the
> engine that answers *"**why**, and what would happen **if** we acted
> differently?"* — the difference between correlation and cause.

Built on a **Structural Causal Model** whose equations are the physics, not a
fitted regression. Fully additive: no V1–V24 API or behaviour changes.

---

## 1. Pearl's ladder of causation

| Rung | Question | Mechanism | Where |
|---|---|---|---|
| 1 · Seeing | `p(y \| x)` — prediction | forward evaluation | `SCM.evaluate` (also V20–V24) |
| 2 · Doing | `p(y \| do(x))` — intervention | cut the mechanism, set it, propagate | `intervention.py` |
| 3 · Imagining | `p(y_x \| x', y')` — counterfactual | abduction → action → prediction | `counterfactual.py` |

Because the structural equations are mechanistic (Hargreaves ET₀, soil water
balance, FAO stress→yield, nutrient & disease loss — all from
`intelligence.physics`), `do(irrigation=+30mm)` propagates through real
hydrology, and a counterfactual is about **this** farm (its latent factors are
recovered by abduction), not the average farm.

---

## 2. The Cause Graph

```
    temp ─► et0 ─┐
    rain ────────┼─► soil_moisture ─► water_stress ─┐
    irrigation ──┘         │                        ├─► yield
    start_moisture ────────┘                        │
    fertilizer_delay ─► nutrient_adequacy ──────────┤
    humidity ─┐                                     │
    soil_moisture ─► disease_pressure ─► disease_severity ┘
```

`causal/graph.py` answers the graph-theoretic questions inference needs:
ancestors/descendants, directed causal chains, **backdoor paths** (confounding
routes), and **d-separation** (is X ⟂ Y given Z?). These drive *identifiability*
— whether an effect can be estimated and what must be adjusted for.

---

## 3. Components

| Deliverable | Module | What it does |
|---|---|---|
| **Structural Causal Model** | `scm.py`, `scm_agri.py` | additive-noise SCM (`V := f_V(pa) + U_V`); `evaluate`, `do`, `abduct`, `counterfactual` |
| **Intervention Analysis** | `intervention.py` | `do()` comparisons, **dose-response curves**, optimal dose |
| **Counterfactual Reasoning** | `counterfactual.py` | abduction→action→prediction + narrative + factor attribution |
| **Treatment Effect Estimation** | `effects.py` | model-based **ATE/CATE** (SCM Monte-Carlo) + data-based **backdoor adjustment**; identifiability check |
| **Root Cause Analysis** | `rootcause.py` | ranks causes by counterfactual repair gain; *but-for* cause; causal chain per cause |
| **Cause Graph** | `graph.py` | DAG structure, paths, d-separation |
| **Causal Q&A** | `queries.py` | why / what-caused / what-if-irrigation / what-if-fertilizer-delay |

---

## 4. The four questions it answers

```python
eng = CausalEngine(crop="Rice", stage="mid")

# WHY is yield low?
eng.why(temp_c=38, rain_mm=1, irrigation_mm=0, humidity_pct=85,
        start_moisture_pct=48, fertilizer_delay_days=12)
# → "yield is 0.167. The biggest cause is 'water_stress' (43% of the recoverable
#    shortfall), acting through water_stress → yield. Recommended fix: set
#    fertilizer_delay_days to 0 → yield ≈ 0.31 (+0.14)."

# WHAT CAUSED this? (any variable)
eng.what_caused("water_stress", temp_c=38, irrigation_mm=0, start_moisture_pct=45)

# WHAT WOULD HAPPEN IF irrigation changed?
eng.what_if_irrigation(50, temp_c=37, rain_mm=1, irrigation_mm=0, start_moisture_pct=50)
# → counterfactual yield + full dose-response curve

# WHAT WOULD HAPPEN IF fertilizer was delayed?
eng.what_if_fertilizer_delay(20, temp_c=30, rain_mm=15, irrigation_mm=20)
# → "Actual yield was 0.81. Had fertilizer delayed 20 days, yield would have been
#    0.57 (0.24 lower)."
```

---

## 5. APIs (`/api/v1/causal/*`, additive)

| Method & path | Purpose |
|---|---|
| `GET  /graph` | the cause graph (nodes, edges, roots) |
| `POST /predict` | forward prediction (rung 1) |
| `POST /why` | root-cause explanation of an outcome |
| `POST /what-caused` | attribution for any variable |
| `POST /what-if/irrigation` | counterfactual + dose-response for irrigation |
| `POST /what-if/fertilizer-delay` | counterfactual + dose-response for fertilizer timing |
| `POST /root-cause` | ranked root causes with repair gains |
| `POST /effect` | treatment effect (ATE) with CI |
| `POST /{farm_id}/why-from-twin` | explain the live V23 twin's projected outcome |

No new database tables: the causal engine is model-based (mechanistic), so there
is nothing to persist — it reasons from the SCM + the farm's context.

---

## 6. Folder structure (new package)

```
causal/
├── graph.py            Cause Graph (DAG, paths, d-separation)
├── scm.py              StructuralCausalModel (evaluate · do · abduct · counterfactual)
├── scm_agri.py         the agronomic SCM (physics-grounded equations)
├── intervention.py     Intervention Analysis (dose-response, optimal dose)
├── counterfactual.py   Counterfactual Reasoning (3-step + narrative)
├── effects.py          Treatment Effect Estimation (SCM ATE + backdoor)
├── rootcause.py        Root Cause Analysis (counterfactual attribution)
├── queries.py          why / what-caused / what-if
├── service.py          CausalEngine composition root
└── api/                routes.py

backend/app/api/v1/__init__.py   causal router registered
tests/test_v25_causal.py         15 tests
```

---

## 7. Guarantees, verified by tests (`test_v25_causal.py`)

- **Cause graph correctness** — ancestry, causal chains, **d-separation**
  (`irrigation ⟂ yield | soil_moisture`) (`test_d_separation`).
- **SCM consistency** — counterfactual with no intervention reproduces the
  factual exactly (`test_scm_counterfactual_consistency`).
- **Abduction** — a farm's unexplained residual is carried into its
  counterfactual (`test_abduction_preserves_unit_specific_residual`).
- **Intervention** — irrigation dose-response is monotone-nondecreasing;
  fertilizer delay reduces yield (`test_irrigation_dose_response_*`, `test_fertilizer_delay_reduces_yield`).
- **Treatment effects** — SCM ATE positive with CI; **backdoor adjustment**
  removes confounding bias toward the true effect
  (`test_scm_ate_positive_for_irrigation`, `test_backdoor_adjustment_reduces_confounding_bias`).
- **Root cause** — identifies the but-for cause; repairing it improves the
  counterfactual outcome (`test_root_cause_identifies_dominant_cause_and_fix_helps`).
- **The four questions** answered with cause + recommendation + direction
  (`test_why_*`, `test_what_if_*`, `test_what_caused_*`).
- **No regression** — V20–V25 = **110/110 passing**.

Run: `pytest tests/test_v25_causal.py -q`
