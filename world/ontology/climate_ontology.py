"""
world/ontology/climate_ontology.py — the Climate Ontology.

Köppen–Geiger climate zones with the agronomic implications that actually change
advice: growing-season length, ET0 range, rainfall pattern, frost risk, whether
the zone is irrigation-dependent. A region (or Country Pack) maps to one or more
zones; the ontology turns a zone into agronomic defaults. Supporting "all
climates" is data: add a zone or a region mapping.
"""

from __future__ import annotations

from typing import Any, Optional

from world.config_loader import load


class ClimateOntology:
    def __init__(self, config_dir: Optional[str] = None) -> None:
        data = load("climates", config_dir)
        self.climates: dict[str, dict] = data["climates"]
        self.regions: dict[str, list[str]] = data.get("regions", {})

    def get(self, zone: str) -> Optional[dict]:
        return self.climates.get(zone)

    def zones_for(self, country_code: str) -> list[str]:
        return self.regions.get(country_code.upper(), [])

    def agronomic_defaults(self, zone: str) -> dict[str, Any]:
        rec = self.climates.get(zone, {})
        lo, hi = rec.get("et0_mm_day", [3.0, 6.0])
        return {"zone": zone, "name": rec.get("name"),
                "growing_season_months": rec.get("growing_season_months"),
                "et0_typical_mm_day": round((lo + hi) / 2, 2),
                "rainfall_pattern": rec.get("rainfall"),
                "frost_risk": rec.get("frost_risk"),
                "irrigation_dependent": rec.get("irrigation_dependent", False)}

    def all_zones(self) -> list[str]:
        return list(self.climates.keys())
