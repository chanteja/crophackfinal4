"""
intelligence/physics.py — Physics layer (Work Package 6).

Irrigation advice grounded in physical process models rather than pure lookup:
  ET0 (Hargreaves-Samani, FAO-56 eq. 52) → ETc via Kc → soil water balance.

Hargreaves is chosen deliberately over Penman-Monteith: it needs only Tmax,
Tmin and latitude — all reliably available in rural India — and stays within
~15% of Penman-Monteith for weekly budgets (Allen et al., 1998). Lowest
maintenance cost for the accuracy needed.
"""

from __future__ import annotations

import math
from datetime import date

# FAO-56 crop coefficients Kc by growth stage (representative values)
KC: dict[str, dict[str, float]] = {
    "Rice":      {"early": 1.05, "mid": 1.20, "late": 0.90},
    "Wheat":     {"early": 0.40, "mid": 1.15, "late": 0.40},
    "Cotton":    {"early": 0.35, "mid": 1.18, "late": 0.60},
    "Maize":     {"early": 0.40, "mid": 1.15, "late": 0.60},
    "Sugarcane": {"early": 0.50, "mid": 1.25, "late": 0.75},
    "Soybean":   {"early": 0.40, "mid": 1.15, "late": 0.50},
    "Tomato":    {"early": 0.60, "mid": 1.15, "late": 0.80},
    "Potato":    {"early": 0.50, "mid": 1.15, "late": 0.75},
    "Onion":     {"early": 0.70, "mid": 1.05, "late": 0.85},
    "Groundnut": {"early": 0.40, "mid": 1.15, "late": 0.60},
    "Mustard":   {"early": 0.35, "mid": 1.10, "late": 0.35},
    "Chilli":    {"early": 0.60, "mid": 1.05, "late": 0.85},
    "Bajra":     {"early": 0.35, "mid": 1.00, "late": 0.30},
    "Jowar":     {"early": 0.35, "mid": 1.05, "late": 0.55},
}

# Available Water Capacity (mm water per m soil depth) by soil type
AWC_MM_PER_M: dict[str, float] = {
    "Sandy": 90.0, "Loamy": 170.0, "Clayey": 200.0, "Black": 210.0, "Red": 130.0,
}

# Effective root zone depth (m) — simplified per stage
ROOT_DEPTH_M: dict[str, float] = {"early": 0.30, "mid": 0.60, "late": 0.60}

# Infiltration efficiency: fraction of applied/rain water reaching root zone
INFILTRATION_EFF: dict[str, float] = {
    "Sandy": 0.70, "Loamy": 0.85, "Clayey": 0.75, "Black": 0.78, "Red": 0.80,
}

LITRES_PER_MM_PER_ACRE = 4046.86  # 1 mm over 1 acre = 4046.86 L


def extraterrestrial_radiation(lat_deg: float, day_of_year: int) -> float:
    """Ra in MJ m⁻² day⁻¹ (FAO-56 eq. 21)."""
    lat = math.radians(lat_deg)
    dr = 1.0 + 0.033 * math.cos(2.0 * math.pi / 365.0 * day_of_year)
    decl = 0.409 * math.sin(2.0 * math.pi / 365.0 * day_of_year - 1.39)
    x = -math.tan(lat) * math.tan(decl)
    ws = math.acos(min(1.0, max(-1.0, x)))
    gsc = 0.0820
    return (24.0 * 60.0 / math.pi) * gsc * dr * (
        ws * math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.sin(ws)
    )


def et0_hargreaves(tmax_c: float, tmin_c: float, lat_deg: float,
                   day_of_year: int | None = None) -> float:
    """Reference evapotranspiration ET0 (mm/day), Hargreaves-Samani (FAO-56 eq. 52)."""
    doy = day_of_year or date.today().timetuple().tm_yday
    tmean = (tmax_c + tmin_c) / 2.0
    ra = extraterrestrial_radiation(lat_deg, doy)
    td = max(0.0, tmax_c - tmin_c)
    et0 = 0.0023 * (tmean + 17.8) * math.sqrt(td) * ra * 0.408  # 0.408 converts MJ→mm
    return max(0.0, et0)


def etc(crop: str, stage: str, et0: float) -> float:
    """Crop evapotranspiration ETc = Kc × ET0 (mm/day)."""
    kc = KC.get(crop, KC["Rice"]).get(stage, 1.0)
    return kc * et0


def water_balance_step(moisture_pct: float, crop: str, stage: str, soil: str,
                       et0: float, rain_mm: float, irrigation_mm: float,
                       irrigation_effective_mm: float = 0.0) -> float:
    """
    One-day root-zone water balance. Returns new moisture (% of field capacity).
      TAW = AWC × root_depth; depletion driven by ETc; recharge by effective
      (infiltrated) rain + irrigation; capped at field capacity (100%).

    irrigation_mm            : gross applied water (infiltration eff applied here)
    irrigation_effective_mm  : water already net of losses (e.g. from
                               deficit_to_litres, which grosses up by 1/eff) —
                               added directly, preventing double-discounting.
    """
    taw_mm = AWC_MM_PER_M.get(soil, 170.0) * ROOT_DEPTH_M.get(stage, 0.5)
    eff = INFILTRATION_EFF.get(soil, 0.80)
    stored_mm = moisture_pct / 100.0 * taw_mm
    stored_mm += (eff * (rain_mm + irrigation_mm) + irrigation_effective_mm
                  - etc(crop, stage, et0))
    return max(0.0, min(100.0, stored_mm / taw_mm * 100.0))


def deficit_to_litres(moisture_pct: float, target_pct: float, crop: str,
                      stage: str, soil: str, land_acres: float,
                      irrigation_method_saving_pct: float = 0.0) -> tuple[float, int]:
    """
    (deficit_mm, litres_to_apply) to raise moisture to target, adjusted for
    infiltration losses and irrigation-method efficiency savings.
    """
    taw_mm = AWC_MM_PER_M.get(soil, 170.0) * ROOT_DEPTH_M.get(stage, 0.5)
    deficit_mm = max(0.0, (target_pct - moisture_pct) / 100.0 * taw_mm)
    eff = INFILTRATION_EFF.get(soil, 0.80)
    gross_mm = deficit_mm / eff
    gross_mm *= (1.0 - irrigation_method_saving_pct / 100.0)
    litres = int(round(gross_mm * LITRES_PER_MM_PER_ACRE * land_acres))
    return (deficit_mm, litres)
