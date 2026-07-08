"""
world/policy_engine.py — the config-driven Policy Engine.

Regulatory reality differs by country: banned agrochemicals, nutrient caps,
stubble-burning bans, drought water restrictions, land-clearing rules. Rather
than bake these into governance code, each Country Pack declares them as *rules
as data*; this engine evaluates them against a proposed action/inputs/variables
and returns block / modify / restrict / allow verdicts with citable reasons.

Adding or amending a regulation for a country is a pack edit — no code change —
which is exactly what "configuration, not code, per country" requires. This
generalises the V20 governance gates to be jurisdiction-aware.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from world.country_pack import CountryPack


@dataclass
class PolicyDecision:
    rule_id: str
    verdict: str                       # allow | block | modify | restrict
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)


class PolicyEngine:
    def __init__(self, pack: CountryPack) -> None:
        self.pack = pack
        self.rules = pack.policies

    def evaluate(self, *, action: Optional[str] = None,
                 inputs: Optional[list[str]] = None,
                 variables: Optional[dict[str, float]] = None,
                 climate_zone: Optional[str] = None) -> list[PolicyDecision]:
        inputs = [i.lower() for i in (inputs or [])]
        variables = variables or {}
        out: list[PolicyDecision] = []
        for r in self.rules:
            t = r.get("type")
            rid = r.get("id", t or "rule")
            if t == "ban" and action and r.get("action") == action:
                out.append(PolicyDecision(rid, "block", r.get("reason", ""),
                                          {"action": action}))
            elif t == "ban_input":
                hit = [i for i in inputs if i in
                       [x.lower() for x in r.get("inputs", [])]]
                if hit:
                    out.append(PolicyDecision(rid, "block", r.get("reason", ""),
                                              {"banned_inputs": hit}))
            elif t == "limit" and r.get("variable") in variables:
                val = float(variables[r["variable"]])
                mx = float(r.get("max", float("inf")))
                if val > mx:
                    out.append(PolicyDecision(
                        rid, "modify", r.get("reason", ""),
                        {"variable": r["variable"], "value": val, "max": mx,
                         "capped_to": mx}))
            elif t == "restrict" and action and r.get("action") == action:
                when = r.get("when", {})
                if not when or (climate_zone and when.get("climate_zone") == climate_zone):
                    out.append(PolicyDecision(rid, "restrict", r.get("reason", ""),
                                              {"action": action, "when": when}))
        return out

    def is_allowed(self, action: str, *, climate_zone: Optional[str] = None,
                   inputs: Optional[list[str]] = None) -> bool:
        return not any(d.verdict == "block" for d in self.evaluate(
            action=action, inputs=inputs, climate_zone=climate_zone))

    def cap_variable(self, name: str, value: float) -> float:
        for d in self.evaluate(variables={name: value}):
            if d.verdict == "modify" and d.detail.get("variable") == name:
                return d.detail["capped_to"]
        return value
