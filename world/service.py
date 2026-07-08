"""
world/service.py — WorldService composition root + per-country context.

Ties the ontologies, unit registry, localisation, packs, regional knowledge and
policy engine into one surface. ``for_country(code)`` returns a ``CountryContext``
that already knows the country's language, currency, unit overrides (e.g. its
bigha), climate, regulations and knowledge — so callers localise, convert, and
govern without touching any subsystem. This is the integration seam: the rest of
the platform stays unchanged and simply asks the WorldService to render/guard
its outputs for a given country.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from world.country_pack import CountryPack
from world.localization import Localization
from world.ontology.climate_ontology import ClimateOntology
from world.ontology.crop_ontology import CropOntology
from world.policy_engine import PolicyEngine
from world.regional_knowledge import RegionalKnowledge
from world.registry import CountryRegistry
from world.units import UnitRegistry


@dataclass
class CountryContext:
    pack: CountryPack
    lang: str
    units: UnitRegistry
    l10n: Localization
    crops: CropOntology
    knowledge: RegionalKnowledge
    policy: PolicyEngine

    # ── localisation ──────────────────────────────────────────────────────
    def t(self, key: str, **params) -> str:
        return self.l10n.translate(key, self.lang, **params)

    def money(self, value: float) -> str:
        return self.l10n.format_currency(value, self.pack.currency, self.lang)

    def number(self, value: float, decimals: int = 2) -> str:
        return self.l10n.format_number(value, self.lang, decimals)

    @property
    def rtl(self) -> bool:
        return self.l10n.is_rtl(self.lang)

    # ── units ─────────────────────────────────────────────────────────────
    def convert(self, value: float, from_unit: str, to_unit: str,
                crop: Optional[str] = None) -> float:
        return self.units.convert(value, from_unit, to_unit, crop=crop)

    def to_display_area(self, value_m2: float) -> tuple[float, str]:
        unit = self.pack.display_unit("area", "hectare")
        return round(self.units.convert(value_m2, "m2", unit), 3), unit

    def to_display_temp(self, value_c: float) -> tuple[float, str]:
        unit = self.pack.display_unit("temperature", "C")
        return self.units.convert(value_c, "C", unit), unit

    # ── crops / knowledge ────────────────────────────────────────────────
    def resolve_crop(self, name: str) -> Optional[str]:
        return self.crops.resolve(name, self.lang)

    def crop_knowledge(self, crop_name: str) -> dict[str, Any]:
        canonical = self.resolve_crop(crop_name) or crop_name
        return self.knowledge.summary(self.pack, canonical)

    # ── localized advisory (integration helper) ──────────────────────────
    def localized_irrigation(self, action: str, *, amount_mm: float = 0.0,
                             climate_zone: Optional[str] = None) -> dict[str, Any]:
        """Render an irrigation decision for THIS country: localised text,
        display units, and a jurisdiction policy check — all from config."""
        rain_unit = self.pack.display_unit("rainfall", "mm")
        amt = round(self.units.convert(amount_mm, "mm", rain_unit), 2)
        key = {"irrigate_today": "advisory.irrigate",
               "irrigate_half": "advisory.irrigate_half",
               "no_irrigation": "advisory.no_irrigation"}.get(action, "advisory.irrigate")
        text = self.t(key, amount=self.number(amt, 1), unit=rain_unit)
        policy = self.policy.evaluate(action="irrigation", climate_zone=climate_zone)
        for d in policy:
            if d.verdict in ("restrict", "block"):
                text += " " + self.t("policy.blocked", reason=d.reason)
        return {"country": self.pack.code, "language": self.lang, "rtl": self.rtl,
                "text": text, "display_amount": amt, "display_unit": rain_unit,
                "policy": [d.__dict__ for d in policy]}

    def profile(self) -> dict[str, Any]:
        return {"code": self.pack.code, "name": self.pack.name,
                "languages": self.pack.languages, "currency": self.pack.currency,
                "units": self.pack.units, "climate_zones": self.pack.climate_zones,
                "crops": self.pack.crops, "schemes": self.pack.schemes,
                "policies": [p.get("id") for p in self.pack.policies]}


class WorldService:
    def __init__(self, config_dir: Optional[str] = None) -> None:
        self.config_dir = config_dir
        self.crops = CropOntology(config_dir)
        self.climate = ClimateOntology(config_dir)
        self.l10n = Localization(config_dir)
        self.registry = CountryRegistry(config_dir)
        self.knowledge = RegionalKnowledge(self.climate)

    def reload(self) -> int:
        return self.registry.reload()

    def countries(self) -> list[str]:
        return self.registry.countries()

    def for_country(self, code: str, lang: Optional[str] = None
                    ) -> Optional[CountryContext]:
        pack = self.registry.get(code)
        if pack is None:
            return None
        units = UnitRegistry(self.config_dir, overrides=pack.unit_overrides())
        # apply pack currency FX overrides if present
        fx = pack.units.get("currency_per_usd")
        if fx:
            units.apply_overrides({"currency_per_usd": fx})
        return CountryContext(
            pack=pack, lang=lang or pack.default_language, units=units,
            l10n=self.l10n, crops=self.crops, knowledge=self.knowledge,
            policy=PolicyEngine(pack))

    def physics_key(self, crop_name: str, lang: Optional[str] = None) -> str:
        canonical = self.crops.resolve(crop_name, lang) or crop_name
        return self.crops.physics_key(canonical)
