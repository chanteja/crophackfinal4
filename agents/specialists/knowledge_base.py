"""
agents/specialists/knowledge_base.py — static domain knowledge used as agent tools.

Government schemes (with simple eligibility predicates over the AgentContext) and
stage-based agronomy tips. Kept declarative and auditable; the Knowledge and
Scheme agents treat these as *tools*, not as their reasoning.
"""

from __future__ import annotations

from typing import Any, Callable

# (name, benefit, predicate) — predicate(ctx) → bool
SCHEMES: list[tuple[str, str, Callable]] = [
    ("PM-KISAN", "₹6,000/yr income support",
     lambda c: True),
    ("PMFBY (Crop Insurance)", "Premium-subsidised yield insurance",
     lambda c: (c.sig("crop_stress", 0) or 0) >= 0.4
               or (c.sig("disease_severity", 0) or 0) >= 0.3),
    ("PMKSY 'Per Drop More Crop' (Drip subsidy)", "Up to 55% micro-irrigation subsidy",
     lambda c: c.irrigation_method in ("Flood", "Furrow")
               and (c.sig("crop_stress", 0) or 0) >= 0.3),
    ("Soil Health Card", "Free soil nutrient testing + advisory",
     lambda c: True),
    ("Kisan Credit Card", "Low-interest crop loan",
     lambda c: c.budget_inr is not None and c.budget_inr < 5000),
]


def eligible_schemes(ctx) -> list[dict[str, str]]:
    out = []
    for name, benefit, pred in SCHEMES:
        try:
            if pred(ctx):
                out.append({"scheme": name, "benefit": benefit})
        except Exception:
            pass
    return out


# stage-based agronomy tips per crop (fallbacks to generic)
AGRONOMY: dict[str, dict[str, str]] = {
    "Rice": {"early": "Maintain 2-3cm standing water; apply basal N.",
             "mid": "Top-dress N at tillering; scout for stem borer & blast.",
             "late": "Drain field 7-10 days before harvest; watch neck blast."},
    "Wheat": {"early": "Ensure crown-root irrigation ~21 DAS.",
              "mid": "Irrigate at jointing & flowering; scout for rust.",
              "late": "Avoid late N; time harvest at grain hardening."},
}


def agronomy_tips(crop: str, stage: str) -> list[str]:
    tip = AGRONOMY.get(crop, {}).get(stage)
    base = [tip] if tip else [f"Follow {stage}-stage best practice for {crop}."]
    return base
