"""
world/ontology/crop_ontology.py — the Crop Ontology.

A canonical, language-neutral crop taxonomy loaded from ``crops.yaml``. Any
local name in any supported language resolves to one canonical id, which in turn
maps to the physics engine's crop coefficients. Supporting "all crops" is then a
data exercise: add an entry (canonical id, family, physics_key, aliases per
language) — no code changes. Unknown crops degrade to a category/climate default
rather than failing.
"""

from __future__ import annotations

from typing import Any, Optional

from world.config_loader import load

_CATEGORY_PHYSICS_FALLBACK = {
    "cereal": "Wheat", "legume": "Soybean", "vegetable": "Tomato",
    "oilseed": "Mustard", "fibre": "Cotton", "sugar": "Sugarcane",
    "root": "Potato", "fruit": "Sugarcane", "plantation": "Sugarcane",
}


class CropOntology:
    def __init__(self, config_dir: Optional[str] = None) -> None:
        data = load("crops", config_dir)
        self.crops: dict[str, dict] = data["crops"]
        self._alias_index: dict[str, str] = {}
        for cid, rec in self.crops.items():
            self._index(cid, cid)
            self._index(cid.replace("_", " "), cid)
            for lang, names in (rec.get("aliases") or {}).items():
                for nm in names:
                    self._index(nm, cid)

    def _index(self, name: str, cid: str) -> None:
        self._alias_index[name.strip().lower()] = cid

    # ── resolution ────────────────────────────────────────────────────────
    def resolve(self, name: str, lang: Optional[str] = None) -> Optional[str]:
        if not name:
            return None
        key = name.strip().lower()
        if key in self.crops:
            return key
        if lang:                       # prefer language-scoped match first
            for cid, rec in self.crops.items():
                if key in [a.lower() for a in (rec.get("aliases", {}).get(lang, []))]:
                    return cid
        return self._alias_index.get(key)

    def get(self, canonical: str) -> Optional[dict]:
        return self.crops.get(canonical)

    def physics_key(self, canonical: str) -> str:
        rec = self.crops.get(canonical)
        if not rec:
            return "Rice"
        return rec.get("physics_key") or \
            _CATEGORY_PHYSICS_FALLBACK.get(rec.get("category", ""), "Rice")

    def local_name(self, canonical: str, lang: str) -> Optional[str]:
        rec = self.crops.get(canonical) or {}
        names = (rec.get("aliases") or {}).get(lang)
        return names[0] if names else None

    def all_ids(self) -> list[str]:
        return list(self.crops.keys())

    def by_category(self, category: str) -> list[str]:
        return [c for c, r in self.crops.items() if r.get("category") == category]

    def stages(self, canonical: str) -> list[str]:
        return (self.crops.get(canonical) or {}).get("stages", [])
