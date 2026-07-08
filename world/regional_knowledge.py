"""
world/regional_knowledge.py — per-region agronomy from Country Packs.

Region-specific facts a global model can't hardcode: crop calendars (when to sow/
harvest in *this* country), locally prevalent diseases, and practice notes. All
sourced from the pack's ``regional_knowledge`` block plus the climate ontology,
so extending coverage is editing data. Falls back gracefully when a country
hasn't populated a given crop yet.
"""

from __future__ import annotations

from typing import Any, Optional

from world.country_pack import CountryPack
from world.ontology.climate_ontology import ClimateOntology


class RegionalKnowledge:
    def __init__(self, climate: Optional[ClimateOntology] = None) -> None:
        self.climate = climate or ClimateOntology()

    def crop_calendar(self, pack: CountryPack, crop: str) -> dict[str, Any]:
        return (pack.regional_knowledge.get("calendars", {}) or {}).get(crop, {})

    def prevalent_diseases(self, pack: CountryPack, crop: str) -> list[str]:
        return (pack.regional_knowledge.get("prevalent_diseases", {}) or {}).get(crop, [])

    def note(self, pack: CountryPack, crop: str) -> Optional[str]:
        return (pack.regional_knowledge.get("notes", {}) or {}).get(crop)

    def price_floor(self, pack: CountryPack, crop: str) -> Optional[float]:
        return pack.price_floors.get(crop)

    def climate_profile(self, pack: CountryPack) -> list[dict[str, Any]]:
        return [self.climate.agronomic_defaults(z) for z in pack.climate_zones]

    def summary(self, pack: CountryPack, crop: str) -> dict[str, Any]:
        return {"country": pack.code, "crop": crop,
                "calendar": self.crop_calendar(pack, crop),
                "prevalent_diseases": self.prevalent_diseases(pack, crop),
                "price_floor": self.price_floor(pack, crop),
                "note": self.note(pack, crop),
                "climate": pack.climate_zones}
