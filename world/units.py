"""
world/units.py — dimensional unit conversion ("all units").

Convert any value between compatible units: area (incl. regional bigha/rai/mu/
feddan), mass/yield (incl. crop-specific bushels), volume, rainfall depth,
temperature (affine), and currency (rate-based). Compound *yield* units like
``bushel/acre`` ↔ ``t/ha`` are handled by converting numerator and denominator
independently. Regional oddities are config — a Country Pack can override, say,
``bigha`` for a specific state without any code change.
"""

from __future__ import annotations

from typing import Optional

from world.config_loader import load

_TEMP = {"C", "F", "K", "celsius", "fahrenheit", "kelvin"}


class UnitRegistry:
    def __init__(self, config_dir: Optional[str] = None,
                 overrides: Optional[dict] = None) -> None:
        u = load("units", config_dir)
        self.dims: dict[str, dict[str, float]] = {
            "area": dict(u["area"]), "mass": dict(u["mass"]),
            "volume": dict(u["volume"]), "length": dict(u["length"])}
        self.bushel_kg: dict[str, float] = dict(u["bushel_kg"])
        self.fx: dict[str, float] = dict(u["currency_per_usd"])
        if overrides:
            self.apply_overrides(overrides)

    def apply_overrides(self, overrides: dict) -> None:
        """Country-pack overrides: {'area': {'bigha': 1618.0}, 'currency_per_usd': {...}}"""
        for dim, mp in overrides.items():
            if dim == "currency_per_usd":
                self.fx.update(mp)
            elif dim in self.dims:
                self.dims[dim].update(mp)

    # ── dimension lookup ─────────────────────────────────────────────────
    def dimension_of(self, unit: str) -> Optional[str]:
        u = unit.strip()
        if u in _TEMP:
            return "temperature"
        if u in self.fx:
            return "currency"
        if u == "bushel":
            return "mass"
        for dim, mp in self.dims.items():
            if u in mp:
                return dim
        return None

    def _mass_factor(self, unit: str, crop: Optional[str]) -> float:
        if unit == "bushel":
            key = (crop or "default").lower()
            return self.bushel_kg.get(key, self.bushel_kg["default"])
        return self.dims["mass"][unit]

    # ── scalar conversion ────────────────────────────────────────────────
    def convert(self, value: float, from_unit: str, to_unit: str, *,
                crop: Optional[str] = None) -> float:
        fu, tu = from_unit.strip(), to_unit.strip()
        if "/" in fu or "/" in tu:
            return self.convert_yield(value, fu, tu, crop=crop)
        df, dt = self.dimension_of(fu), self.dimension_of(tu)
        if df is None or dt is None or df != dt:
            raise ValueError(f"incompatible units: {from_unit} → {to_unit}")
        if df == "temperature":
            return self._temp(value, fu, tu)
        if df == "currency":
            return round(value / self.fx[fu] * self.fx[tu], 4)
        if df == "mass":
            base = value * self._mass_factor(fu, crop)
            return round(base / self._mass_factor(tu, crop), 6)
        base = value * self.dims[df][fu]
        return round(base / self.dims[df][tu], 6)

    # ── compound yield conversion (mass/area) ────────────────────────────
    def convert_yield(self, value: float, from_unit: str, to_unit: str, *,
                      crop: Optional[str] = None) -> float:
        fm, fa = [x.strip() for x in from_unit.split("/")]
        tm, ta = [x.strip() for x in to_unit.split("/")]
        base = value * self._mass_factor(fm, crop) / self.dims["area"][fa]  # kg/m2
        return round(base * self.dims["area"][ta] / self._mass_factor(tm, crop), 6)

    # ── temperature (affine) ─────────────────────────────────────────────
    @staticmethod
    def _to_c(v: float, u: str) -> float:
        u = u.lower()
        if u in ("f", "fahrenheit"):
            return (v - 32) * 5 / 9
        if u in ("k", "kelvin"):
            return v - 273.15
        return v

    def _temp(self, v: float, fu: str, tu: str) -> float:
        c = self._to_c(v, fu)
        tu = tu.lower()
        if tu in ("f", "fahrenheit"):
            return round(c * 9 / 5 + 32, 4)
        if tu in ("k", "kelvin"):
            return round(c + 273.15, 4)
        return round(c, 4)

    def set_fx(self, code: str, per_usd: float) -> None:
        self.fx[code] = per_usd
