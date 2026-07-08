"""
app/services/advisory_service.py

v7 Fixes:
  - Timezone comparison bug: _get_cached_weather compared timezone-aware
    fetched_at (UTC from DB) against datetime.now() (naive local time),
    raising TypeError in some environments. Fixed: use datetime.now(timezone.utc)
    consistently throughout.
  - _cache_weather: same fix — datetime.now() → datetime.now(timezone.utc)
  - All v6 fixes retained (5-step calculation, harvest guard, state centroids,
    OWM 2.5 free tier, weather DB caching, rain adjustment unification).
"""

import dataclasses
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import httpx

from backend.app.core.config import settings

logger = logging.getLogger(__name__)

# ── Crop data ─────────────────────────────────────────────────
CROP_DATA = {
    "Wheat":     {"early": 800,  "mid": 1500, "late": 900,  "early_max": 20, "mid_max": 70,  "season": "Rabi",      "duration": 120},
    "Rice":      {"early": 1200, "mid": 2000, "late": 1400, "early_max": 20, "mid_max": 65,  "season": "Kharif",    "duration": 120},
    "Cotton":    {"early": 700,  "mid": 1300, "late": 800,  "early_max": 25, "mid_max": 75,  "season": "Kharif",    "duration": 180},
    "Maize":     {"early": 600,  "mid": 1100, "late": 700,  "early_max": 20, "mid_max": 55,  "season": "Kharif",    "duration": 90},
    "Sugarcane": {"early": 1500, "mid": 2500, "late": 2000, "early_max": 60, "mid_max": 180, "season": "Perennial", "duration": 365},
    "Soybean":   {"early": 500,  "mid": 900,  "late": 600,  "early_max": 18, "mid_max": 55,  "season": "Kharif",    "duration": 100},
    "Tomato":    {"early": 400,  "mid": 800,  "late": 500,  "early_max": 15, "mid_max": 45,  "season": "Rabi",      "duration": 90},
    "Potato":    {"early": 450,  "mid": 850,  "late": 550,  "early_max": 15, "mid_max": 50,  "season": "Rabi",      "duration": 100},
    "Onion":     {"early": 350,  "mid": 700,  "late": 450,  "early_max": 15, "mid_max": 50,  "season": "Rabi",      "duration": 120},
    "Groundnut": {"early": 400,  "mid": 800,  "late": 500,  "early_max": 20, "mid_max": 60,  "season": "Kharif",    "duration": 110},
    "Mustard":   {"early": 350,  "mid": 650,  "late": 400,  "early_max": 20, "mid_max": 55,  "season": "Rabi",      "duration": 100},
    "Chilli":    {"early": 350,  "mid": 700,  "late": 450,  "early_max": 15, "mid_max": 50,  "season": "Kharif",    "duration": 150},
    "Bajra":     {"early": 300,  "mid": 550,  "late": 350,  "early_max": 15, "mid_max": 45,  "season": "Kharif",    "duration": 80},
    "Jowar":     {"early": 320,  "mid": 580,  "late": 380,  "early_max": 15, "mid_max": 50,  "season": "Kharif",    "duration": 100},
}

SOIL_MULTIPLIER = {
    "Sandy":  {"mult": 1.3,  "desc": "Drains fast — needs more frequent watering"},
    "Loamy":  {"mult": 1.0,  "desc": "Balanced retention — ideal for most crops"},
    "Clayey": {"mult": 0.8,  "desc": "Retains water — less frequent watering needed"},
    "Black":  {"mult": 0.85, "desc": "High moisture retention — reduce irrigation"},
    "Red":    {"mult": 1.15, "desc": "Moderate drainage — slightly higher water need"},
}

IRRIGATION_SAVING = {
    "Flood":             0,
    "Furrow":           10,
    "Sprinkler":        25,
    "Drip":             40,
    "Sub-surface Drip": 50,
    # FIX V14: "Rainfed" is mapped from IVR DTMF digit 4 in callbot_engine.py.
    # Without this entry, any IVR water advisory call with method=4 raises ValueError.
    # Rainfed = no active irrigation; treat same as Flood (0% artificial saving).
    "Rainfed":           0,
}

STATE_CENTROIDS = {
    "Punjab":          (31.15, 75.34),
    "Haryana":         (29.06, 76.09),
    "Uttar Pradesh":   (26.85, 80.91),
    "Maharashtra":     (19.75, 75.71),
    "Andhra Pradesh":  (15.91, 79.74),
    "Karnataka":       (15.32, 75.71),
    "Tamil Nadu":      (10.37, 78.66),
    "Madhya Pradesh":  (23.47, 77.95),
    "Rajasthan":       (27.02, 74.22),
    "Gujarat":         (22.26, 71.19),
    "Bihar":           (25.09, 85.31),
    "West Bengal":     (22.99, 87.85),
    "Odisha":          (20.94, 85.10),
    "Telangana":       (17.85, 79.09),
    "Chhattisgarh":    (21.27, 81.87),
}

# V16 FIX: IVR DISTRICT_MAP returns district names (Guntur, Krishna, Warangal,
# Karimnagar, Other) but STATE_CENTROIDS only has state names. Lookup always
# fell through to INDIA_CENTROID → wrong weather/water data for all IVR calls.
# Added DISTRICT_CENTROIDS covering all IVR-reachable districts plus common ones.
DISTRICT_CENTROIDS: dict = {
    # Andhra Pradesh / Telangana (core IVR districts)
    "Guntur":      (16.30,  80.44),
    "Krishna":     (16.61,  80.80),
    "Warangal":    (17.97,  79.60),
    "Karimnagar":  (18.43,  79.13),
    # Major agricultural districts across states
    "Amritsar":    (31.63,  74.87),
    "Ludhiana":    (30.90,  75.85),
    "Patiala":     (30.34,  76.39),
    "Karnal":      (29.69,  76.99),
    "Hisar":       (29.15,  75.72),
    "Sirsa":       (29.53,  75.02),
    "Meerut":      (28.98,  77.71),
    "Bareilly":    (28.36,  79.41),
    "Lakhimpur":   (27.95,  80.77),
    "Indore":      (22.72,  75.86),
    "Ujjain":      (23.18,  75.77),
    "Nagpur":      (21.15,  79.09),
    "Nashik":      (20.00,  73.78),
    "Belagavi":    (15.85,  74.50),
    "Raichur":     (16.20,  77.36),
    "Erode":       (11.34,  77.73),
    "Thanjavur":   (10.79,  79.14),
    "Guntur":      (16.30,  80.44),
    "Karimnagar":  (18.43,  79.13),
    "Hanumangarh": (29.58,  74.33),
    "Sri Ganganagar": (29.91, 73.88),
    "Jorhat":      (26.75,  94.22),
    "Nagaon":      (26.35,  92.69),
    "Alappuzha":   ( 9.49,  76.33),
    "Palakkad":    (10.77,  76.65),
    "Gwalior":     (26.22,  78.18),
    "Other":       (20.59,  78.96),   # India centroid
}

# Unified lookup: check district-level first, then state-level
def get_gps(location: str, default=None):
    """Return (lat, lng) for a district or state name, or INDIA_CENTROID."""
    _default = default or INDIA_CENTROID
    return (
        DISTRICT_CENTROIDS.get(location)
        or STATE_CENTROIDS.get(location)
        or _default
    )

INDIA_CENTROID = (20.5937, 78.9629)


@dataclass
class DayForecast:
    date: str
    temp_max: float
    temp_min: float
    rain_prob: float
    description: str
    irrigate: bool
    litres: int
    timing: str
    reason: str


@dataclass
class WaterAdvisoryResult:
    crop: str
    land_acres: float
    growth_stage: str
    days_since_planting: int
    today_litres: int
    seven_day_schedule: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    risks: list = field(default_factory=list)
    total_week_litres: int = 0


class AdvisoryService:

    async def get_weather_forecast(self, lat: float, lng: float) -> dict:
        """Fetch 7-day forecast. Checks DB cache first (6h TTL), then API."""
        cached = await self._get_cached_weather(lat, lng)
        if cached:
            return cached

        weather = None
        if settings.OPENWEATHER_API_KEY:
            weather = await self._fetch_owm_25(lat, lng)

        if not weather:
            logger.warning(f"Weather API unavailable for ({lat}, {lng}) — using fallback")
            weather = self._fallback_weather(lat)

        await self._cache_weather(lat, lng, weather)
        return weather

    async def calculate_advisory(
        self,
        crop: str,
        land_acres: float,
        soil_type: str,
        irrigation: str,
        plant_date_str: str,
        lat: float = INDIA_CENTROID[0],
        lng: float = INDIA_CENTROID[1],
        state: Optional[str] = None,
    ) -> WaterAdvisoryResult:

        if crop not in CROP_DATA:
            raise ValueError(f"Unknown crop '{crop}'. Supported: {sorted(CROP_DATA.keys())}")
        if soil_type not in SOIL_MULTIPLIER:
            raise ValueError(f"Unknown soil type. Supported: {list(SOIL_MULTIPLIER.keys())}")
        if irrigation not in IRRIGATION_SAVING:
            raise ValueError(f"Unknown irrigation type. Supported: {list(IRRIGATION_SAVING.keys())}")

        crop_data = CROP_DATA[crop]

        if lat == INDIA_CENTROID[0] and lng == INDIA_CENTROID[1] and state:
            lat, lng = STATE_CENTROIDS.get(state, INDIA_CENTROID)

        stage_key, stage_label, days = self._get_stage(plant_date_str, crop_data)
        weather = await self.get_weather_forecast(lat, lng)
        daily = weather.get("daily", [])

        base = crop_data[stage_key] * land_acres
        today_wx   = daily[0] if daily else {}
        today_temp = today_wx.get("temp_day", 30)
        today_rain = today_wx.get("rain_prob", 10)

        water, steps = self._apply_adjustments(
            base, today_temp, today_rain, soil_type, irrigation,
            land_acres, crop_data[stage_key], stage_label,
        )

        schedule = []
        for i, day_wx in enumerate(daily[:7]):
            d_temp = day_wx.get("temp_day", 30)
            d_rain = day_wx.get("rain_prob", 10)
            d_desc = day_wx.get("description", "Clear")
            d_date = (date.today() + timedelta(days=i)).strftime("%d %b")
            d_tmax = day_wx.get("temp_max", d_temp)
            d_tmin = day_wx.get("temp_min", d_temp - 8)

            d_water, _ = self._apply_adjustments(
                base, d_temp, d_rain, soil_type, irrigation,
                land_acres, crop_data[stage_key], stage_label,
            )
            d_water = max(0, int(d_water))
            should_irrigate = d_rain < 60 and d_water > 0

            schedule.append(DayForecast(
                date=d_date,
                temp_max=round(d_tmax, 1),
                temp_min=round(d_tmin, 1),
                rain_prob=round(d_rain),
                description=d_desc.title(),
                irrigate=should_irrigate,
                litres=d_water if should_irrigate else 0,
                timing=self._get_timing(d_temp, should_irrigate),
                reason=self._day_reason(d_temp, d_rain),
            ))

        risks = self._detect_risks(daily)
        total = sum(d.litres for d in schedule)

        return WaterAdvisoryResult(
            crop=crop,
            land_acres=land_acres,
            growth_stage=stage_label,
            days_since_planting=days,
            today_litres=int(water),
            seven_day_schedule=[dataclasses.asdict(d) for d in schedule],
            steps=steps,
            risks=risks,
            total_week_litres=total,
        )

    # ── Weather API ────────────────────────────────────────────

    async def _fetch_owm_25(self, lat: float, lng: float) -> Optional[dict]:
        url = "https://api.openweathermap.org/data/2.5/forecast"
        params = {
            "lat": lat, "lon": lng,
            "units": "metric",
            "cnt": 40,
            "appid": settings.OPENWEATHER_API_KEY,
        }
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(url, params=params)
                resp.raise_for_status()
                raw = resp.json()
            return self._normalise_owm_25(raw)
        except Exception as e:
            logger.warning(f"OWM 2.5 request failed: {e}")
            return None

    def _normalise_owm_25(self, raw: dict) -> dict:
        from collections import defaultdict
        buckets: dict = defaultdict(list)
        for entry in raw.get("list", []):
            day_key = entry["dt_txt"][:10]
            buckets[day_key].append(entry)

        daily = []
        for day_key in sorted(buckets.keys())[:7]:
            entries = buckets[day_key]
            temps   = [e["main"]["temp"] for e in entries]
            rains   = [e.get("pop", 0) * 100 for e in entries]
            descs   = [e["weather"][0]["description"] for e in entries]
            daily.append({
                "temp_day":    round(sum(temps) / len(temps), 1),
                "temp_max":    round(max(temps), 1),
                "temp_min":    round(min(temps), 1),
                "rain_prob":   round(max(rains), 1),
                "description": descs[len(descs) // 2],
                "wind_speed":  entries[len(entries) // 2].get("wind", {}).get("speed", 0),
            })

        return {"daily": daily}

    def _fallback_weather(self, lat: float = INDIA_CENTROID[0]) -> dict:
        base_temp = max(15, min(40, 45 - abs(lat - 8) * 0.8))
        return {
            "daily": [
                {
                    "temp_day": base_temp,
                    "temp_max": base_temp + 4,
                    "temp_min": base_temp - 8,
                    "rain_prob": 10,
                    "description": "Partly cloudy (estimated)",
                    "wind_speed": 10,
                }
                for _ in range(7)
            ]
        }

    # ── DB weather cache ───────────────────────────────────────
    # FIX: Use datetime.now(timezone.utc) consistently.
    # Previously mixed naive (datetime.now()) and aware (DB column timezone=True)
    # datetimes, causing TypeError on comparison in some Python/DB combos.

    async def _get_cached_weather(self, lat: float, lng: float) -> Optional[dict]:
        try:
            from backend.app.core.database import AsyncSessionLocal
            from backend.app.models.models import WeatherCache
            from sqlalchemy import select, func

            async with AsyncSessionLocal() as db:
                stmt = select(WeatherCache).where(
                    func.round(WeatherCache.lat, 2) == round(lat, 2),
                    func.round(WeatherCache.lng, 2) == round(lng, 2),
                )
                row = (await db.execute(stmt)).scalar_one_or_none()

                if not row:
                    return None

                # FIX: Use UTC-aware now() for safe comparison with tz-aware DB col
                now_utc = datetime.now(timezone.utc)
                fetched = row.fetched_at
                if fetched.tzinfo is None:
                    # Treat naive timestamps as UTC (defensive fallback)
                    fetched = fetched.replace(tzinfo=timezone.utc)

                age = now_utc - fetched
                if age.total_seconds() > 6 * 3600:
                    await db.delete(row)
                    await db.commit()
                    return None

                return row.data
        except Exception as e:
            logger.debug(f"Weather cache read failed: {e}")
            return None

    async def _cache_weather(self, lat: float, lng: float, data: dict) -> None:
        try:
            from backend.app.core.database import AsyncSessionLocal
            from backend.app.models.models import WeatherCache
            from sqlalchemy import select, func

            async with AsyncSessionLocal() as db:
                stmt = select(WeatherCache).where(
                    func.round(WeatherCache.lat, 2) == round(lat, 2),
                    func.round(WeatherCache.lng, 2) == round(lng, 2),
                )
                existing = (await db.execute(stmt)).scalar_one_or_none()

                if existing:
                    existing.data = data
                    # FIX: Use UTC-aware timestamp
                    existing.fetched_at = datetime.now(timezone.utc)
                else:
                    db.add(WeatherCache(lat=lat, lng=lng, data=data))

                await db.commit()
        except Exception as e:
            logger.debug(f"Weather cache write failed: {e}")

    # ── Calculation helpers ────────────────────────────────────

    def _get_stage(self, plant_date_str: str, crop_data: dict):
        try:
            planted = datetime.strptime(plant_date_str, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Invalid date format. Use YYYY-MM-DD (e.g. 2025-11-15).")
        if planted > date.today():
            raise ValueError("Planting date cannot be in the future.")

        days = (date.today() - planted).days

        if crop_data["season"] != "Perennial" and days > crop_data["duration"] + 30:
            raise ValueError(
                f"Planting date is {days} days ago — this crop's typical duration is "
                f"{crop_data['duration']} days. Please check the planting date or "
                f"enter a new season's planting date."
            )

        if days <= crop_data["early_max"]: return "early", "Early Growth",         days
        if days <= crop_data["mid_max"]:   return "mid",   "Mid Season",           days
        return                                    "late",  "Late / Harvest Stage", days

    def _apply_adjustments(self, base, temp, rain, soil, irrigation, land, base_rate, stage):
        water = base
        steps = []

        steps.append({
            "n": 1,
            "desc": f"Base — {stage}",
            "adj": f"{base_rate} L/acre × {land} acres",
            "val": round(water),
        })

        if   temp > 42: adj, note = 0.25,  f"Extreme heat ({temp}°C) → +25%"
        elif temp > 35: adj, note = 0.15,  f"Hot ({temp}°C) → +15%"
        elif temp < 10: adj, note = -0.20, f"Cold ({temp}°C) → −20%"
        elif temp < 18: adj, note = -0.10, f"Cool ({temp}°C) → −10%"
        else:           adj, note = 0.0,   f"Normal temp ({temp}°C) → no adjustment"
        water *= (1 + adj)
        steps.append({"n": 2, "desc": "Temperature", "adj": note, "val": round(water)})

        if   rain > 70: adj, note = -0.60, f"Heavy rain ({rain}%) → −60%"
        elif rain > 45: adj, note = -0.35, f"Moderate rain ({rain}%) → −35%"
        elif rain > 20: adj, note = -0.15, f"Light rain ({rain}%) → −15%"
        else:           adj, note = 0.0,   f"Low rain chance ({rain}%) → no reduction"
        water *= (1 + adj)
        steps.append({"n": 3, "desc": "Rain probability", "adj": note, "val": round(water)})

        sm = SOIL_MULTIPLIER[soil]
        water *= sm["mult"]
        steps.append({"n": 4, "desc": f"Soil ({soil})", "adj": sm["desc"], "val": round(water)})

        saving = IRRIGATION_SAVING[irrigation]
        water *= (1 - saving / 100)
        steps.append({
            "n": 5,
            "desc": f"{irrigation} irrigation",
            "adj": f"Saves {saving}% vs flood irrigation",
            "val": round(water),
        })

        return max(0.0, water), steps

    def _get_timing(self, temp: float, should_irrigate: bool) -> str:
        if not should_irrigate:
            return "Skip — rain expected"
        if temp > 38:
            return "5:30–7:30 AM and 6:00–7:00 PM (extreme heat — avoid midday)"
        if temp > 32:
            return "6:00–8:00 AM and 6:00–7:00 PM"
        return "6:00–8:00 AM (morning irrigation recommended)"

    def _day_reason(self, temp: float, rain: float) -> str:
        if rain > 70: return "Skip — high rain probability"
        if temp > 40: return "Water twice — extreme heat stress risk"
        if temp > 35: return "Slight increase — above-normal heat"
        if rain > 40: return "Reduced — partial rain expected"
        return "Normal schedule"

    def _detect_risks(self, daily: list) -> list:
        risks = []
        for i, day in enumerate(daily[:4]):
            temp = day.get("temp_max", day.get("temp_day", 30))
            rain = day.get("rain_prob", 0)
            wind = day.get("wind_speed", 0) * 3.6
            label = "Today" if i == 0 else f"Day {i + 1}"

            if temp > 42:
                risks.append({"type": "Extreme Heat", "level": "High", "day": label,
                    "tip": "Water at dawn and dusk. Apply mulch. Avoid working in the field midday."})
            elif temp > 38:
                risks.append({"type": "Heat Stress", "level": "Medium", "day": label,
                    "tip": "Increase watering frequency. Watch for wilting after noon."})
            if rain > 80 and wind > 50:
                risks.append({"type": "Storm Warning", "level": "High", "day": label,
                    "tip": "Secure young plants and supports. Avoid sprinkler irrigation before storm."})
            elif rain > 85:
                risks.append({"type": "Heavy Rain", "level": "Medium", "day": label,
                    "tip": "Check field drainage. Skip irrigation. Watch for waterlogging in clayey soil."})
            if temp < 5:
                risks.append({"type": "Frost Risk", "level": "High", "day": label,
                    "tip": "Cover crops with protective sheets tonight. Light irrigation before sunset helps."})
            if wind > 60:
                risks.append({"type": "High Winds", "level": "Medium", "day": label,
                    "tip": "Avoid sprinkler irrigation. Check staking on tall crops."})

        if not risks:
            risks.append({
                "type": "No Significant Risks",
                "level": "Safe",
                "day": "This Week",
                "tip": "Conditions are favourable. Maintain regular irrigation schedule.",
            })
        return risks


advisory_service = AdvisoryService()
