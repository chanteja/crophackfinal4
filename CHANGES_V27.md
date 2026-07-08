# CHANGES V27 — Worldwide Deployment

Generalises the platform to **all crops, countries, climates, units and
languages** — with new countries supported by **configuration, not code**. Fully
additive; no existing API changed. See `WORLDWIDE.md`.

## New package `world/`
- **config/** — the configuration tree: `crops.yaml`, `climates.yaml`,
  `units.yaml`, `locales/*.yaml`, and `packs/*.yaml` (Country Packs). Adding a
  country = adding a pack file.
- **ontology/** — Crop Ontology (multilingual aliases → canonical → physics
  mapping) and Climate Ontology (Köppen zones → agronomic defaults).
- **units.py** — dimensional Unit Conversion: area (bigha/rai/mu/feddan), mass/
  yield (crop-specific bushels), volume, rainfall, temperature, currency,
  compound yields; per-country overrides.
- **localization.py** — Localization Layer: catalogs, fallback, RTL, Indian/
  Western number grouping, currency formatting.
- **country_pack.py / registry.py** — pack schema + directory discovery
  (no-code add; bad packs skipped, not fatal).
- **regional_knowledge.py** — calendars, prevalent diseases, price floors, notes.
- **policy_engine.py** — rules-as-data governance (bans, nutrient caps, banned
  inputs, climate-zone water restrictions).
- **service.py** — `WorldService` / `CountryContext`: resolve · convert ·
  localise · govern (integration seam; other subsystems unchanged).

Shipped Country Packs: IN, US, BR, KE. `WORLD_CONFIG_DIR` overrides the config tree.

## APIs (additive) — `/api/v1/world`
`countries`, `countries/{code}`, `convert`, `crops/resolve`, `crops`,
`climate/{zone}`, `localize`, `countries/{code}/knowledge`,
`countries/{code}/policy`, `countries/{code}/advisory`.

No new DB tables — entirely configuration-driven.

## Tests
`tests/test_v27_world.py` — 13 tests incl. the headline add-a-country-by-config
guarantee, multilingual crop resolution, regional unit overrides, RTL/grouping,
and jurisdiction policy. Full suite: **134/134 passing**.
