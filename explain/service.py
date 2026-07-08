"""
explain/service.py — ExplanationService composition root.

One entry point — ``explain(model_output, model_kind)`` — dispatches to the right
adapter, validates against the stable contract, and stores the self-contained
record. Swapping the model behind a recommendation is just changing ``model_kind``
(or registering a new adapter); callers, storage, and renderers are untouched.
This IS "the explanation survives model replacement", operationalised.
"""

from __future__ import annotations

from typing import Any, Optional

from explain.adapters import ADAPTERS
from explain.registry import CURRENT_VERSION
from explain.render import to_html, to_markdown
from explain.schema import Explanation
from explain.store import ExplanationStore, InMemoryExplanationStore
from explain.validate import validate


class ExplanationService:
    def __init__(self, store: Optional[ExplanationStore] = None) -> None:
        self.store = store or InMemoryExplanationStore()

    def explain(self, model_output: Any, *, model_kind: str = "generic",
                persist: bool = True, **adapter_kw) -> Explanation:
        adapter = ADAPTERS.get(model_kind, ADAPTERS["generic"])
        exp = adapter(model_output, **adapter_kw)
        errors = validate(exp)
        if errors:                                       # a broken adapter can't ship
            raise ValueError(f"explanation failed contract validation: {errors}")
        if persist:
            self.store.save(exp)
        return exp

    def get(self, explanation_id: str) -> Optional[Explanation]:
        return self.store.get(explanation_id)

    def render(self, explanation_id: str, fmt: str = "md") -> Optional[str]:
        exp = self.get(explanation_id)
        if exp is None:
            return None
        return to_html(exp) if fmt == "html" else to_markdown(exp)

    def validate(self, exp: Any) -> list[str]:
        return validate(exp)

    def schema_info(self) -> dict[str, Any]:
        from explain.validate import REQUIRED_TOP
        return {"current_version": CURRENT_VERSION, "required_fields": REQUIRED_TOP,
                "adapters": list(ADAPTERS.keys())}
