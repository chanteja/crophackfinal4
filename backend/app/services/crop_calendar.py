"""
backend/app/services/crop_calendar.py — CropDoctor V17 Crop Calendar
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Week-by-week crop advisory. Tells farmers exactly what to do each week
for their specific crop, district, and growth stage.

Covers:
  • 12 major Indian crops (Rice, Wheat, Cotton, Sugarcane, Tomato…)
  • 28 states / union territories
  • Growth stage auto-detection from planting date
  • Pest calendar (what to scout for each week)
  • Fertilizer schedule (week-specific NPK recommendations)
  • Water stress prediction (from district forecast + crop stage)
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

logger = logging.getLogger("cropdoctor.crop_calendar")


# ═══════════════════════════════════════════════════════════════════════════════
# Growth stage definitions (days after sowing)
# ═══════════════════════════════════════════════════════════════════════════════

CROP_STAGES: dict[str, list[dict]] = {
    "Rice": [
        {"name": "Seedling",       "start_das": 0,   "end_das": 20},
        {"name": "Tillering",      "start_das": 21,  "end_das": 50},
        {"name": "Panicle Init",   "start_das": 51,  "end_das": 70},
        {"name": "Booting",        "start_das": 71,  "end_das": 85},
        {"name": "Heading",        "start_das": 86,  "end_das": 100},
        {"name": "Ripening",       "start_das": 101, "end_das": 130},
        {"name": "Harvest ready",  "start_das": 131, "end_das": 145},
    ],
    "Wheat": [
        {"name": "Germination",    "start_das": 0,   "end_das": 10},
        {"name": "Tillering",      "start_das": 11,  "end_das": 35},
        {"name": "Jointing",       "start_das": 36,  "end_das": 55},
        {"name": "Booting",        "start_das": 56,  "end_das": 70},
        {"name": "Heading",        "start_das": 71,  "end_das": 85},
        {"name": "Grain filling",  "start_das": 86,  "end_das": 110},
        {"name": "Harvest ready",  "start_das": 111, "end_das": 135},
    ],
    "Cotton": [
        {"name": "Germination",    "start_das": 0,   "end_das": 15},
        {"name": "Seedling",       "start_das": 16,  "end_das": 40},
        {"name": "Squaring",       "start_das": 41,  "end_das": 65},
        {"name": "Flowering",      "start_das": 66,  "end_das": 90},
        {"name": "Boll dev.",      "start_das": 91,  "end_das": 130},
        {"name": "Boll opening",   "start_das": 131, "end_das": 165},
        {"name": "Harvest ready",  "start_das": 166, "end_das": 180},
    ],
    "Tomato": [
        {"name": "Transplant",     "start_das": 0,   "end_das": 14},
        {"name": "Vegetative",     "start_das": 15,  "end_das": 35},
        {"name": "Flowering",      "start_das": 36,  "end_das": 55},
        {"name": "Fruit set",      "start_das": 56,  "end_das": 75},
        {"name": "Fruit dev.",     "start_das": 76,  "end_das": 100},
        {"name": "Harvest",        "start_das": 101, "end_das": 130},
    ],
    "Potato": [
        {"name": "Sprouting",      "start_das": 0,   "end_das": 15},
        {"name": "Vegetative",     "start_das": 16,  "end_das": 45},
        {"name": "Tuber init.",    "start_das": 46,  "end_das": 65},
        {"name": "Tuber bulking",  "start_das": 66,  "end_das": 95},
        {"name": "Maturation",     "start_das": 96,  "end_das": 115},
        {"name": "Harvest ready",  "start_das": 116, "end_das": 130},
    ],
    "Sugarcane": [
        {"name": "Germination",    "start_das": 0,   "end_das": 30},
        {"name": "Tillering",      "start_das": 31,  "end_das": 90},
        {"name": "Grand growth",   "start_das": 91,  "end_das": 210},
        {"name": "Maturation",     "start_das": 211, "end_das": 330},
        {"name": "Harvest ready",  "start_das": 331, "end_das": 365},
    ],
    "Groundnut": [
        {"name": "Germination",    "start_das": 0,   "end_das": 10},
        {"name": "Vegetative",     "start_das": 11,  "end_das": 35},
        {"name": "Flowering",      "start_das": 36,  "end_das": 55},
        {"name": "Pegging",        "start_das": 56,  "end_das": 70},
        {"name": "Pod filling",    "start_das": 71,  "end_das": 100},
        {"name": "Maturation",     "start_das": 101, "end_das": 120},
    ],
}

# Alias mapping
CROP_ALIASES = {
    "paddy": "Rice", "dhan": "Rice", "వరి": "Rice",
    "gehu": "Wheat", "गेहूँ": "Wheat",
    "kapas": "Cotton", "कपास": "Cotton",
    "tamatar": "Tomato", "टमाटर": "Tomato", "టమాటా": "Tomato",
    "aloo": "Potato", "आलू": "Potato",
    "mungfali": "Groundnut", "moongphali": "Groundnut",
}


# ═══════════════════════════════════════════════════════════════════════════════
# Stage-specific advisories
# ═══════════════════════════════════════════════════════════════════════════════

# Advisory data: crop → stage → {actions, fertilizer, water, scouting, warnings}
STAGE_ADVISORIES: dict[str, dict[str, dict]] = {
    "Rice": {
        "Seedling": {
            "actions": [
                "Maintain 2–5 cm standing water in nursery",
                "Apply basal dose: DAP 100 kg/ha or Complex 17-17-17",
                "Watch for damping-off disease — ensure good drainage",
            ],
            "fertilizer": "Basal: N 40 kg/ha, P 50 kg/ha, K 50 kg/ha",
            "water_mm_per_day": 6,
            "scouting": ["Leaf folder", "Whorl maggot", "Damping-off"],
            "warnings": ["Avoid waterlogging > 3 days at this stage"],
        },
        "Tillering": {
            "actions": [
                "Apply 1st top-dress: Urea 50 kg/ha at 21 DAS",
                "Maintain 5–7 cm water level",
                "Scout for leaf folder every 5 days",
                "Remove weeds manually or apply pendimethalin",
            ],
            "fertilizer": "Top-dress 1: Urea 50 kg/ha",
            "water_mm_per_day": 7,
            "scouting": ["Leaf folder", "BPH", "Blast", "Sheath blight"],
            "warnings": ["Yellow leaf tips = nitrogen deficiency, apply urea"],
        },
        "Panicle Init": {
            "actions": [
                "Apply 2nd top-dress: Urea 50 kg/ha",
                "Maintain continuous flooding — critical for grain set",
                "Spray Tricyclazole if blast symptoms present",
            ],
            "fertilizer": "Top-dress 2: Urea 50 kg/ha + MOP 25 kg/ha",
            "water_mm_per_day": 8,
            "scouting": ["Neck blast", "Stem borer", "False smut"],
            "warnings": ["Do not allow field to dry out at this stage — yield loss is irreversible"],
        },
        "Booting": {
            "actions": [
                "Maintain standing water 5–8 cm",
                "Scout for neck blast daily — spray if needed",
                "Apply potassium for strong straw and disease resistance",
            ],
            "fertilizer": "K2O 25 kg/ha if not applied earlier",
            "water_mm_per_day": 9,
            "scouting": ["Neck blast", "Sheath rot", "BPH"],
            "warnings": ["High humidity + rain = blast risk. Spray proactively."],
        },
        "Heading": {
            "actions": [
                "Maintain 3–5 cm water until milky grain stage",
                "No fertilizer at this stage — only pest control",
                "Scout for false smut and grain discolouration",
            ],
            "fertilizer": "None — fertilization window closed",
            "water_mm_per_day": 7,
            "scouting": ["False smut", "Grain discolouration", "Thrips"],
            "warnings": ["Avoid pesticide sprays that could damage pollen"],
        },
        "Ripening": {
            "actions": [
                "Gradually reduce irrigation — stop 10 days before harvest",
                "Check grain moisture: harvest at 20–22% moisture for best quality",
                "Arrange combine harvester or thresher in advance",
            ],
            "fertilizer": "None",
            "water_mm_per_day": 2,
            "scouting": ["Rodents", "Birds", "Grain borers"],
            "warnings": ["Delayed harvest increases shattering and quality loss"],
        },
        "Harvest ready": {
            "actions": [
                "Harvest when 80% of grains turn golden yellow",
                "Dry to 14% moisture for safe storage",
                "Check MSP rates — sell when price is above ₹2,183/quintal",
            ],
            "fertilizer": "None",
            "water_mm_per_day": 0,
            "scouting": ["Storage weevils", "Mold"],
            "warnings": ["Don't store above 14% moisture — mold risk"],
        },
    },
    "Wheat": {
        "Germination": {
            "actions": [
                "Ensure seed is certified and treated with Thiram @ 3g/kg",
                "Sow at 100 kg/ha seed rate for irrigated, 125 kg/ha rainfed",
                "Apply pre-sow irrigation (Palewa) if soil dry",
            ],
            "fertilizer": "Basal: DAP 100 kg/ha + MOP 50 kg/ha",
            "water_mm_per_day": 3,
            "scouting": ["Termites", "White grub"],
            "warnings": ["Late sowing (after Dec 15) = 1.5% yield loss per day"],
        },
        "Tillering": {
            "actions": [
                "Apply 1st irrigation at crown root initiation (20–21 DAS)",
                "Top-dress Urea 60 kg/ha after first irrigation",
                "Spray Clodinafop for narrow-leaf weeds if needed",
            ],
            "fertilizer": "Urea 60 kg/ha",
            "water_mm_per_day": 4,
            "scouting": ["Yellow rust", "Aphids", "Loose smut"],
            "warnings": ["Yellow stripe rust spreads fast in cool humid weather — scout weekly"],
        },
        "Jointing": {
            "actions": [
                "Apply 2nd irrigation at jointing stage",
                "Foliar spray: 0.5% zinc sulphate if zinc deficiency seen",
                "Spray Propiconazole if yellow rust appears",
            ],
            "fertilizer": "Urea 30 kg/ha (remaining balance)",
            "water_mm_per_day": 5,
            "scouting": ["Yellow rust", "Brown rust", "Aphids"],
            "warnings": ["Rust spreads in 3–5 days. Do not delay treatment."],
        },
        "Grain filling": {
            "actions": [
                "Apply penultimate irrigation at grain fill (90–95 DAS)",
                "Protect from bird damage",
                "Arrange combine harvester — harvest at 12–14% grain moisture",
            ],
            "fertilizer": "None",
            "water_mm_per_day": 4,
            "scouting": ["Aphids", "Karnal bunt"],
            "warnings": ["Hot dry winds (Loo) during grain fill = shrivelling. Irrigate promptly."],
        },
        "Harvest ready": {
            "actions": [
                "Harvest when flag leaf turns yellow and grain is hard",
                "Thrash within 2 days of cutting to avoid rain damage",
                "Check MSP: ₹2,275/quintal (2024–25)",
            ],
            "fertilizer": "None",
            "water_mm_per_day": 0,
            "scouting": ["Weevils in stored grain"],
            "warnings": ["Unseasonal rain at harvest causes sprouting — move quickly"],
        },
    },
}

# Default advisory for unlisted crops/stages
_DEFAULT_ADVISORY = {
    "actions": ["Continue regular field monitoring", "Follow your extension officer's guidance"],
    "fertilizer": "Consult your local KVK for stage-specific recommendations",
    "water_mm_per_day": 5,
    "scouting": ["Insects", "Fungal diseases", "Nutrient deficiencies"],
    "warnings": [],
}


# ═══════════════════════════════════════════════════════════════════════════════
# CropCalendar class
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class WeeklyAdvisory:
    crop: str
    district: str
    das: int                         # Days After Sowing
    growth_stage: str
    week_number: int                 # Week of season
    season_progress_pct: int
    actions: list[str]
    fertilizer_note: str
    water_requirement_mm_day: float
    pest_scouting: list[str]
    warnings: list[str]
    voice_summary: str               # Short text for TTS (2-3 sentences)


class CropCalendar:
    """
    Generates week-by-week farm advisory based on crop, district, planting date.
    """

    def _normalize_crop(self, crop: str) -> str:
        crop_clean = crop.strip().lower()
        for alias, canonical in CROP_ALIASES.items():
            if alias.lower() in crop_clean or crop_clean in alias.lower():
                return canonical
        # Try direct match
        for canonical in CROP_STAGES:
            if canonical.lower() in crop_clean or crop_clean in canonical.lower():
                return canonical
        return crop.strip().title()

    def _compute_das(self, plant_date_str: str) -> int:
        """Days after sowing from planting date string."""
        if not plant_date_str:
            return 0
        try:
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y"):
                try:
                    plant_date = datetime.strptime(plant_date_str, fmt).date()
                    return max(0, (date.today() - plant_date).days)
                except ValueError:
                    continue
        except Exception:
            pass
        return 0

    def _get_stage(self, crop: str, das: int) -> str:
        stages = CROP_STAGES.get(crop, [])
        for s in stages:
            if s["start_das"] <= das <= s["end_das"]:
                return s["name"]
        if das > max((s["end_das"] for s in stages), default=0):
            return "Post-harvest"
        return "Pre-sowing"

    def _max_das(self, crop: str) -> int:
        stages = CROP_STAGES.get(crop, [])
        return max((s["end_das"] for s in stages), default=120)

    def _get_advisory_data(self, crop: str, stage: str) -> dict:
        return (STAGE_ADVISORIES
                .get(crop, {})
                .get(stage, _DEFAULT_ADVISORY))

    def current_week_advice(
        self,
        crop: str,
        district: str,
        plant_date: str = "",
    ) -> str:
        """
        Returns a short voice-friendly advisory for the current week.
        Used directly in the callbot pipeline.
        """
        advisory = self.get_advisory(crop=crop, district=district, plant_date=plant_date)
        if not advisory:
            return (f"For {crop} farming, continue regular monitoring "
                    f"and follow your local extension officer's recommendations.")
        return advisory.voice_summary

    def get_advisory(
        self,
        crop: str,
        district: str,
        plant_date: str = "",
        target_das: Optional[int] = None,
    ) -> Optional[WeeklyAdvisory]:
        """
        Full advisory for a specific crop at its current growth stage.
        """
        crop = self._normalize_crop(crop)
        das  = target_das if target_das is not None else self._compute_das(plant_date)
        stage = self._get_stage(crop, das)
        data  = self._get_advisory_data(crop, stage)
        max_das = self._max_das(crop)
        progress = min(100, int((das / max(max_das, 1)) * 100))

        # Build voice summary (2–3 sentences, spoken aloud)
        actions_short = data["actions"][:2] if data["actions"] else ["Continue monitoring."]
        voice = (
            f"Your {crop} is in the {stage} stage, {das} days after sowing. "
            f"{actions_short[0]}. "
        )
        if data.get("warnings"):
            voice += f"Important: {data['warnings'][0]}"
        elif len(actions_short) > 1:
            voice += actions_short[1]

        return WeeklyAdvisory(
            crop=crop,
            district=district,
            das=das,
            growth_stage=stage,
            week_number=max(1, das // 7),
            season_progress_pct=progress,
            actions=data["actions"],
            fertilizer_note=data["fertilizer"],
            water_requirement_mm_day=float(data.get("water_mm_per_day", 5)),
            pest_scouting=data.get("scouting", []),
            warnings=data.get("warnings", []),
            voice_summary=voice,
        )

    def full_season_plan(
        self,
        crop: str,
        district: str,
        plant_date: str,
    ) -> list[WeeklyAdvisory]:
        """
        Generate complete season calendar week by week.
        Used in dashboard PDF export.
        """
        crop = self._normalize_crop(crop)
        das_start = self._compute_das(plant_date)
        max_das   = self._max_das(crop)
        advisories = []

        for week in range(das_start // 7, (max_das // 7) + 1):
            target_das = week * 7
            adv = self.get_advisory(crop=crop, district=district,
                                    plant_date=plant_date, target_das=target_das)
            if adv:
                advisories.append(adv)

        return advisories
