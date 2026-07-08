"""
explain/store.py — self-contained explanation records that outlive models.

An explanation is stored as its full serialised dict (schema_version + model
provenance + every field). Retrieval migrates it forward to the current schema
and materialises it — so a record written years ago by a since-retired model
still loads, validates and renders. Nothing about retrieval depends on the model
being present.
"""

from __future__ import annotations

from typing import Any, Optional, Protocol, runtime_checkable

from explain.registry import load as load_migrated
from explain.schema import Explanation


@runtime_checkable
class ExplanationStore(Protocol):
    def save(self, exp: Explanation) -> None: ...
    def get(self, explanation_id: str) -> Optional[Explanation]: ...
    def by_decision(self, decision_id: str) -> list[Explanation]: ...


class InMemoryExplanationStore:
    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {}      # id -> serialised dict

    def save(self, exp: Explanation) -> None:
        self._rows[exp.explanation_id] = exp.to_dict()

    def get(self, explanation_id: str) -> Optional[Explanation]:
        d = self._rows.get(explanation_id)
        return load_migrated(d) if d else None           # migrate on read

    def by_decision(self, decision_id: str) -> list[Explanation]:
        return [load_migrated(d) for d in self._rows.values()
                if d.get("decision_id") == decision_id]

    def all_raw(self) -> list[dict[str, Any]]:
        return list(self._rows.values())
