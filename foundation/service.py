"""
foundation/service.py — FoundationService composition root + integration.

Builds (and caches) a pretrained FoundationModel and maps the platform's
existing state objects — a V20 ``FarmState`` or a V23 live ``TwinState`` — onto
the unified ``FoundationInput``, so one embedding and one multi-domain prediction
are available everywhere WITHOUT changing those subsystems. The embedding is also
offered as a feature other layers (agrilearn, agents, causal) can consume.
"""

from __future__ import annotations

from typing import Any, Optional

from foundation.model import FoundationModel
from foundation.pretrain import pretrain
from foundation.schema import FoundationInput

_DEFAULT: Optional[FoundationModel] = None


def get_model(*, n: int = 3000, epochs: int = 110) -> FoundationModel:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = FoundationModel(pretrain(n=n, epochs=epochs))
    return _DEFAULT


class FoundationService:
    def __init__(self, model: Optional[FoundationModel] = None) -> None:
        self.model = model or get_model()

    # ── unified predictions ───────────────────────────────────────────────
    def embed(self, inp: FoundationInput) -> list[float]:
        return self.model.embed(inp)

    def predict_all(self, inp: FoundationInput) -> dict[str, float]:
        return self.model.predict_all(inp)

    def predict(self, inp: FoundationInput, domain: str) -> Optional[float]:
        return self.model.predict(inp, domain)

    def retrieve(self, inp: FoundationInput, k: int = 8) -> list[dict[str, Any]]:
        return self.model.retrieve(inp, k=k)

    def augmented(self, inp: FoundationInput, domain: str, **kw) -> dict[str, Any]:
        return self.model.predict_augmented(inp, domain, **kw)

    def observe(self, key: str, inp: FoundationInput,
                outcomes: dict[str, float]) -> dict[str, float]:
        return self.model.observe(key, inp, outcomes)

    def info(self) -> dict[str, Any]:
        return self.model.info()

    # ── context builders (integration, no subsystem changes) ──────────────
    @staticmethod
    def input_from_farm_state(fs, *, market_price: float = 2000.0,
                              nitrogen_index: float = 0.6) -> FoundationInput:
        def val(e, d):
            return e.value if e is not None else d
        return FoundationInput(
            crop=fs.crop, soil_type=fs.soil_type, stage=fs.growth_stage,
            temp_c=val(fs.temp_c, 30.0),
            rain_mm=(fs.forecast_rain_mm.value if fs.forecast_rain_mm else 5.0),
            humidity_pct=60.0, irrigation_mm=0.0,
            soil_moisture_pct=val(fs.soil_moisture, 60.0),
            disease_pressure=(fs.disease.top[1] if fs.disease.probs else 0.1),
            market_price=market_price, nitrogen_index=nitrogen_index,
            days_since_planting=fs.days_since_planting, lat=fs.lat)

    @staticmethod
    def input_from_twin(s, *, market_price: Optional[float] = None,
                        nitrogen_index: float = 0.6) -> FoundationInput:
        return FoundationInput(
            crop=s.crop, soil_type=s.soil_type, stage=s.growth_stage,
            temp_c=(s.get("temp_c") or 30.0),
            rain_mm=(s.get("forecast_rain_mm") or 5.0),
            humidity_pct=(s.get("humidity_pct") or 60.0), irrigation_mm=0.0,
            soil_moisture_pct=(s.get("soil_moisture_pct") or 60.0),
            disease_pressure=(s.get("disease_severity") or 0.1),
            market_price=(market_price if market_price is not None
                          else (s.get("market_price") or 2000.0)),
            nitrogen_index=nitrogen_index, ndvi=(s.get("ndvi") or 0.6),
            days_since_planting=s.days_since_planting(), lat=s.lat)
