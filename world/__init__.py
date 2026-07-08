"""
world/ — CropDoctor Worldwide Deployment Layer (V27).

Generalises the platform from "India + a fixed crop list" to *anywhere*, for
*any* crop, climate, unit system and language — driven by **configuration, not
code**. Adding a country is dropping a Country Pack YAML into ``world/config/
packs/``; no Python changes.

Components (all data-driven):
    ontology/crop_ontology.py     canonical crops + multilingual aliases + physics map
    ontology/climate_ontology.py  Köppen–Geiger zones → agronomic defaults
    units.py                      dimensional unit conversion (incl. regional units)
    localization.py               i18n catalogs, locale number/currency/date, RTL
    country_pack.py               the per-country config bundle + loader
    registry.py                   discovers packs from the config dir (no-code add)
    regional_knowledge.py         per-region agronomy / calendars / price references
    policy_engine.py              rules-as-data: water limits, banned chemicals, subsidies
    service.py                    WorldService — resolve · convert · localise · govern

Config lives in ``world/config`` (overridable via the ``WORLD_CONFIG_DIR`` env
var), so operators customise deployments without forking the code.
"""

__version__ = "27.0.0"
