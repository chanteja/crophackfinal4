"""
explain/registry.py — schema versioning + forward migration.

The explanation contract is versioned. When it evolves, OLD stored explanations
are migrated forward to the current version by pure functions registered here —
so a record written by a retired model, under an older schema, still loads and
renders under today's code. Consumers pin to ``CURRENT_VERSION``; producers may
have written any known version.
"""

from __future__ import annotations

from typing import Any, Callable

from explain.schema import SCHEMA_VERSION

CURRENT_VERSION = SCHEMA_VERSION
KNOWN_VERSIONS = ["0.9", "1.0"]

# migration: version -> function(dict) -> dict (advances one step)
_MIGRATIONS: dict[str, Callable[[dict], dict]] = {}


def migration(from_version: str):
    def deco(fn: Callable[[dict], dict]) -> Callable[[dict], dict]:
        _MIGRATIONS[from_version] = fn
        return fn
    return deco


@migration("0.9")
def _v09_to_v10(d: dict) -> dict:
    """Example forward migration: 0.9 lacked structured risk + expected blocks."""
    d = dict(d)
    d.setdefault("risk", {"level": "unknown", "score": None, "downside_p10": None,
                          "factors": []})
    d.setdefault("expected", {"yield_frac": d.get("expected_yield"),
                              "gain": d.get("expected_gain"),
                              "cost": d.get("expected_cost"), "net": None,
                              "currency": "INR", "horizon_days": None})
    d.setdefault("citations", [])
    d.setdefault("trace", [])
    d["schema_version"] = "1.0"
    return d


def migrate(d: dict[str, Any], to_version: str = CURRENT_VERSION) -> dict[str, Any]:
    """Advance a stored explanation dict to ``to_version`` via the chain."""
    d = dict(d)
    ver = d.get("schema_version", CURRENT_VERSION)
    guard = 0
    while ver != to_version and ver in _MIGRATIONS and guard < 10:
        d = _MIGRATIONS[ver](d)
        ver = d.get("schema_version")
        guard += 1
    return d


def load(d: dict[str, Any]):
    """Migrate to current, then materialise a schema object."""
    from explain.schema import Explanation
    return Explanation.from_dict(migrate(d))
