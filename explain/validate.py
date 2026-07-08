"""
explain/validate.py — contract validation.

Checks that an explanation (dict or object) conforms to the stable schema:
provenance present, the recommendation explained, and every required field with a
sane type/range. Consumers validate against THIS contract, not against any model
— so an explanation that validates today will validate after the model behind it
is replaced.
"""

from __future__ import annotations

from typing import Any

from explain.schema import Explanation, SCHEMA_VERSION

REQUIRED_TOP = ["schema_version", "explanation_id", "model_name", "recommendation",
                "confidence", "uncertainty", "expected", "risk", "evidence",
                "reasoning_graph", "alternatives", "citations", "trace"]


def validate(exp: Any) -> list[str]:
    d = exp.to_dict() if isinstance(exp, Explanation) else dict(exp)
    errors: list[str] = []
    for k in REQUIRED_TOP:
        if k not in d:
            errors.append(f"missing required field: {k}")
    if d.get("recommendation") is None:
        errors.append("recommendation must be present (even if 'abstain')")
    conf = d.get("confidence") or {}
    score = conf.get("score")
    if score is None or not (0.0 <= float(score) <= 1.0):
        errors.append("confidence.score must be in [0,1]")
    unc = d.get("uncertainty") or {}
    iv = unc.get("interval") or []
    if len(iv) != 2 or iv[0] > iv[1]:
        errors.append("uncertainty.interval must be [lo, hi] with lo<=hi")
    if not isinstance(d.get("evidence"), list):
        errors.append("evidence must be a list")
    rg = d.get("reasoning_graph") or {}
    node_ids = {n["id"] for n in rg.get("nodes", [])}
    for e in rg.get("edges", []):
        if e["source"] not in node_ids or e["target"] not in node_ids:
            errors.append(f"reasoning edge references unknown node: {e}")
    # citations referenced by evidence must exist
    cit_ids = {c["id"] for c in d.get("citations", [])}
    for ev in d.get("evidence", []):
        for cid in ev.get("citation_ids", []):
            if cid not in cit_ids:
                errors.append(f"evidence cites unknown citation: {cid}")
    return errors


def is_valid(exp: Any) -> bool:
    return not validate(exp)
