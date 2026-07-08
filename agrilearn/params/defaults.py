"""
agrilearn/params/defaults.py — cold-start defaults (single source of truth).

These mirror the V20 static constants exactly. They are the *prior* the
learners start from; every one is overridden as soon as enough scoped outcome
evidence exists. Nothing in the platform ever hard-codes a magic number that
isn't listed here, so "what could be learned" is auditable in one place.
"""

from __future__ import annotations

# observation.SOURCE_TRUST
SOURCE_TRUST = {
    "weather_api": 0.95, "weather_cache": 0.80, "climatology": 0.55,
    "vision_onnx": 0.85, "vision_llm": 0.55, "farmer_report": 0.50,
    "regional_heatmap": 0.60, "district_dataset": 0.65, "sensor": 0.90,
    "default_prior": 0.30,
}

# bayes.CHANNEL_TRUST
CHANNEL_TRUST = {"vision_onnx": 0.85, "vision_llm": 0.55,
                 "symptom_report": 0.45, "regional_heatmap": 0.35}

# estimation.STRESS_THRESHOLD_PCT
STRESS_THRESHOLD = {"early": 55.0, "mid": 60.0, "late": 45.0}

# estimation.HIGH_HUMIDITY_DISEASES (ambient disease pressure prior)
DISEASE_PRIOR = {"Late Blight": 0.10, "Blast": 0.08, "Early Blight": 0.06}

# estimation yield response factor (Ky)
KY_YIELD_RESPONSE = 1.05

# decision.UtilityWeights
UTILITY_WEIGHTS = {
    "yield_w": 0.40, "profit_w": 0.30, "risk_w": 0.15, "water_w": 0.10,
    "variance_penalty": 0.05, "tail_penalty": 0.10,
}
