"""
world/country_pack.py — the Country Pack (per-country configuration bundle).

A Country Pack is the single unit of "add a country". It declares everything
region-specific — languages, currency, unit system + regional overrides, climate
zones, crops grown, price floors, subsidy schemes, regulatory policies, and
regional knowledge — as data. The loader validates the minimum required shape;
everything else is optional and defaulted. NOTHING here is code: a new country is
a new YAML file in ``config/packs/``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class CountryPack:
    code: str
    name: str
    default_language: str
    languages: list[str]
    currency: str
    timezone: str = ""
    units: dict[str, Any] = field(default_factory=dict)
    climate_zones: list[str] = field(default_factory=list)
    crops: list[str] = field(default_factory=list)
    price_floors: dict[str, float] = field(default_factory=dict)
    schemes: list[dict] = field(default_factory=list)
    policies: list[dict] = field(default_factory=list)
    regional_knowledge: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_dict(cls, d: dict) -> "CountryPack":
        c = d.get("country", {})
        missing = [k for k in ("code", "name", "default_language", "currency")
                   if not c.get(k)]
        if missing:
            raise ValueError(f"country pack missing required fields: {missing}")
        return cls(
            code=c["code"].upper(), name=c["name"],
            default_language=c["default_language"],
            languages=c.get("languages", [c["default_language"]]),
            currency=c["currency"], timezone=c.get("timezone", ""),
            units=d.get("units", {}), climate_zones=d.get("climate_zones", []),
            crops=d.get("crops", []), price_floors=d.get("price_floors", {}),
            schemes=d.get("schemes", []), policies=d.get("policies", []),
            regional_knowledge=d.get("regional_knowledge", {}), raw=d)

    def unit_overrides(self) -> dict:
        ov = dict(self.units.get("overrides", {}))
        return ov

    def display_unit(self, kind: str, default: str = "") -> str:
        return self.units.get(kind, default)
