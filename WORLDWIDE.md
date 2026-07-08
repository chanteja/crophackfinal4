# WORLDWIDE DEPLOYMENT — CropDoctor V27

> One codebase, any country. The platform generalises to **all crops, countries,
> climates, units and languages** — and crucially, **supporting a new country is
> configuration, not code**: add a Country Pack YAML and it works.

Fully additive: no V1–V26 API or behaviour changes.

---

## 1. The design rule: config over code

Everything region-specific lives in `world/config/` data files. Adding a country
= adding `world/config/packs/<CC>.yaml`. No imports, no `if country == …`, no
redeploy of logic. The `WORLD_CONFIG_DIR` env var points at an operator's own
config tree, so deployments are customised without forking.

This is proven by `test_add_new_country_by_config_only`: it writes a Nigeria
pack to a temp config dir and the country is immediately discoverable, localised,
unit-correct, and policy-governed — with **zero** Python written.

---

## 2. Components

| Deliverable | Module / data | What it does |
|---|---|---|
| **Crop Ontology** | `ontology/crop_ontology.py` + `config/crops.yaml` | canonical crops, multilingual aliases, family/category, physics mapping |
| **Climate Ontology** | `ontology/climate_ontology.py` + `config/climates.yaml` | Köppen–Geiger zones → agronomic defaults (season, ET0, frost, irrigation-dependence) |
| **Unit Conversion** | `units.py` + `config/units.yaml` | area (incl. bigha/rai/mu/feddan), mass/yield (crop-specific bushels), volume, rainfall, temperature, currency; compound yields |
| **Localization Layer** | `localization.py` + `config/locales/*.yaml` | i18n catalogs, locale number/currency/date, Indian vs Western grouping, RTL |
| **Country Packs** | `country_pack.py` + `config/packs/*.yaml` | the per-country config bundle |
| **Registry** | `registry.py` | discovers packs from the config dir (no-code add) |
| **Regional Knowledge** | `regional_knowledge.py` | crop calendars, prevalent diseases, price floors, notes — per country |
| **Policy Engine** | `policy_engine.py` | rules-as-data: bans, nutrient caps, banned inputs, zone water restrictions |
| **Integration** | `service.py` | `WorldService` / `CountryContext` — resolve · convert · localise · govern |

---

## 3. What a Country Pack contains

```yaml
country: {code: US, name: United States, default_language: en,
          languages: [en, es], currency: USD, timezone: America/Chicago}
units: {area: acre, yield: bushel/acre, temperature: F, rainfall: inch}
climate_zones: [Dfa, Dfb, Cfa, BSk, Csa, BWh]
crops: [maize, soybean, wheat, cotton, sorghum, barley, potato, tomato]
price_floors: {maize: 4.20, soybean: 11.50}
schemes: [{id: ARC-PLC, benefit: "USDA price support"}, ...]
policies:
  - {id: max_n_watershed, type: limit, variable: nitrogen_kg_ha, max: 250,
     reason: "Nutrient management plan."}
regional_knowledge:
  calendars: {maize: {main: {sow: April, harvest: October}}}
  prevalent_diseases: {maize: [Gray Leaf Spot]}
```

Shipped packs: **IN, US, BR, KE**. Adding **NG** (or any country) = one more file.

---

## 4. One decision, rendered per country

The same base irrigation decision, localised + unit-converted + policy-checked
from config alone:

| Country | Language | Output |
|---|---|---|
| IN | Hindi | `आज सिंचाई करें: 25.0 mm पानी दें।` (in BWh zone, appends the groundwater restriction) |
| US | English | `Irrigate today: apply 1.0 inch of water.` (25 mm → inch, °F, $) |
| IN currency | — | `₹50,000.00` (Indian grouping) · 1 ha → **3.954 bigha** |

Crop names resolve across languages: `paddy/dhan/arroz → rice`, `corn/makka/maíz →
maize`, each mapped to the physics engine's coefficients.

---

## 5. APIs (`/api/v1/world/*`, additive)

| Method & path | Purpose |
|---|---|
| `GET  /countries` | discovered countries + any pack load errors |
| `GET  /countries/{code}` | full country profile |
| `POST /convert` | unit conversion (country/crop-aware) |
| `GET  /crops/resolve?name=&lang=` | resolve a local crop name → canonical + physics key |
| `GET  /crops` · `GET /climate/{zone}` | ontology lookups |
| `POST /localize` | translate a message key into any language |
| `GET  /countries/{code}/knowledge?crop=` | regional agronomy |
| `POST /countries/{code}/policy` | evaluate an action/inputs/variables against local rules |
| `POST /countries/{code}/advisory` | localised, unit-correct, policy-checked advisory |

No new DB tables — the layer is entirely configuration-driven.

---

## 6. Folder structure (new package)

```
world/
├── config/                     ← THE configuration (edit this, not code)
│   ├── crops.yaml              crop ontology
│   ├── climates.yaml           climate ontology
│   ├── units.yaml              unit definitions + FX
│   ├── locales/{en,hi,es,ar}.yaml   message catalogs
│   └── packs/{IN,US,BR,KE}.yaml      country packs  ← add a file = add a country
├── config_loader.py            config-dir resolution (YAML/JSON, env override)
├── ontology/crop_ontology.py · climate_ontology.py
├── units.py                    unit conversion engine
├── localization.py             i18n + locale formatting
├── country_pack.py             pack schema + loader
├── registry.py                 pack discovery
├── regional_knowledge.py       per-region agronomy
├── policy_engine.py            rules-as-data governance
├── service.py                  WorldService + CountryContext
└── api/                        routes.py

backend/app/api/v1/__init__.py  world router registered
tests/test_v27_world.py         13 tests
```

---

## 7. Guarantees, verified by tests (`test_v27_world.py`)

- **Config over code** — a new country (Nigeria) is added by a pack file and
  fully works, no code changed (`test_add_new_country_by_config_only`).
- **Resilience** — a malformed pack is skipped and recorded; others still load
  (`test_bad_pack_is_skipped_not_fatal`).
- **All crops** — local names in many languages resolve to canonical + physics
  (`test_crop_resolution_across_languages`).
- **All units** — area (incl. regional bigha/rai/mu), crop-specific bushels,
  temperature, currency, compound yields; regional overrides
  (`test_unit_conversions_*`, `test_regional_unit_override`).
- **All languages** — translation, fallback, RTL, Indian vs Western number
  grouping (`test_localization_*`, `test_locale_number_formatting`).
- **All climates** — Köppen zone agronomic defaults (`test_climate_zone_agronomic_defaults`).
- **Jurisdiction policy** — bans, caps, zone-conditional restrictions
  (`test_policy_engine_ban_limit_restrict`).
- **End-to-end** — one decision rendered per country in its language, units and
  regulations (`test_country_context_localizes_converts_and_governs`).
- **No regression** — V20–V27 = **134/134 passing**.

Run: `pytest tests/test_v27_world.py -q`
