"""
foundation/pretrain.py — representation learning from physics.

We pretrain the shared encoder on a *self-consistent* multi-domain dataset: for
thousands of sampled farm situations we compute domain targets from the causal
SCM (Water, Climate, Nutrition, Disease, Yield are its mechanistic outputs) plus
transparent Market and Soil functions. Because every label comes from one
coherent world model, the encoder learns a representation where the domains are
*mutually consistent* — irrigation that lowers water stress also lifts yield in
the same latent geometry. This is exactly what a foundation model should capture
and what a pile of independently-trained models cannot.
"""

from __future__ import annotations

import numpy as np

from intelligence import physics
from causal.scm_agri import build_agri_scm, context_from
from foundation.schema import (CROPS, DOMAINS, FoundationInput, SOILS, STAGES,
                               vectorize)

_MARKET_FLOOR = {"Rice": 2200, "Wheat": 2100, "Cotton": 6500, "Maize": 1900,
                 "Sugarcane": 3000, "Soybean": 3800, "Tomato": 1200,
                 "Potato": 1300, "Onion": 1500, "Groundnut": 5500}
_AWC = physics.AWC_MM_PER_M


def _market_favorability(crop: str, price: float) -> float:
    floor = _MARKET_FLOOR.get(crop, price)
    return float(max(0.0, min(1.0, (price - 0.8 * floor) / (0.5 * floor + 1e-6))))


def _soil_health(inp: FoundationInput) -> float:
    awc = _AWC.get(inp.soil_type, 150.0) / 210.0            # water-holding
    retention = min(1.0, inp.soil_moisture_pct / 80.0)
    return float(max(0.0, min(1.0, 0.4 * awc + 0.35 * inp.nitrogen_index
                              + 0.25 * retention)))


def _sample_input(rng: np.random.Generator) -> FoundationInput:
    return FoundationInput(
        crop=CROPS[rng.integers(len(CROPS))],
        soil_type=SOILS[rng.integers(len(SOILS))],
        stage=STAGES[rng.integers(len(STAGES))],
        temp_c=float(rng.uniform(20, 42)), rain_mm=float(rng.uniform(0, 40)),
        humidity_pct=float(rng.uniform(35, 95)),
        irrigation_mm=float(rng.choice([0, 0, 10, 20, 30, 40, 50])),
        soil_moisture_pct=float(rng.uniform(25, 90)),
        fertilizer_delay_days=float(rng.choice([0, 0, 5, 10, 15, 20])),
        nitrogen_index=float(rng.uniform(0.2, 0.95)),
        market_price=float(rng.uniform(800, 7000)),
        days_since_planting=int(rng.integers(5, 160)),
        ndvi=float(rng.uniform(0.2, 0.9)), lat=float(rng.uniform(8, 34)))


def _targets(inp: FoundationInput) -> list[float]:
    scm = build_agri_scm(crop=inp.crop, soil_type=inp.soil_type, stage=inp.stage,
                         lat=inp.lat)
    ctx = context_from(temp_c=inp.temp_c, rain_mm=inp.rain_mm,
                       irrigation_mm=inp.irrigation_mm, humidity_pct=inp.humidity_pct,
                       start_moisture_pct=inp.soil_moisture_pct,
                       fertilizer_delay_days=inp.fertilizer_delay_days)
    v = scm.evaluate(ctx)
    # DOMAINS order: disease, nutrition, water, climate, yield, market, soil
    return [v["disease_severity"], v["nutrient_adequacy"], v["water_stress"],
            v["et0"], v["yield"], _market_favorability(inp.crop, inp.market_price),
            _soil_health(inp)]


def generate_dataset(n: int = 4000, seed: int = 11):
    rng = np.random.default_rng(seed)
    X, Y, inputs = [], [], []
    for _ in range(n):
        inp = _sample_input(rng)
        X.append(vectorize(inp))
        Y.append(_targets(inp))
        inputs.append(inp)
    return np.asarray(X), np.asarray(Y), inputs


def pretrain(n: int = 4000, *, hidden: int = 24, epochs: int = 120,
             seed: int = 11):
    from foundation.encoder import FoundationEncoder
    X, Y, _ = generate_dataset(n, seed)
    enc = FoundationEncoder(X.shape[1], hidden=hidden, n_tasks=len(DOMAINS))
    enc.fit(X, Y, epochs=epochs, lr=0.06, recon_weight=0.25, seed=seed)
    return enc
