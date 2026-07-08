"""
foundation/continual.py — continual improvement of the foundation adapters.

Ground truth arrives one farm at a time. ``ingest`` folds each observation into
the relevant domain adapters with a single online SGD step (the frozen shared
encoder is untouched, so there is no catastrophic forgetting across domains) and
tracks a rolling prediction error per domain — so "the model gets better with
use" is *measured*, not asserted. Periodic ``consolidate`` does a batch ridge
refit from the accumulated buffer for stability.
"""

from __future__ import annotations

from collections import deque
from typing import Any, Optional


class ContinualImprover:
    def __init__(self, model, *, lr: float = 0.05, window: int = 100) -> None:
        self.model = model
        self.lr = lr
        self._err: dict[str, deque] = {}
        self._buffer: list[tuple[list[float], dict[str, float]]] = []

    def ingest(self, inp, observed: dict[str, float]) -> dict[str, float]:
        z = self.model.embed(inp)
        errs: dict[str, float] = {}
        for domain, y in observed.items():
            ad = self.model.adapter(domain)
            if ad is None:
                continue
            e = ad.partial_update(z, float(y), lr=self.lr)
            errs[domain] = round(e, 5)
            self._err.setdefault(domain, deque(maxlen=100)).append(e)
        self._buffer.append((list(z), dict(observed)))
        return errs

    def rolling_error(self, domain: str) -> Optional[float]:
        dq = self._err.get(domain)
        return round(sum(dq) / len(dq), 5) if dq else None

    def consolidate(self, domain: str, ridge: float = 1.0) -> bool:
        """Batch ridge refit for a domain from the accumulated buffer."""
        Z = [z for z, obs in self._buffer if domain in obs]
        y = [obs[domain] for z, obs in self._buffer if domain in obs]
        if len(Z) < 10:
            return False
        self.model.adapter(domain).fit(Z, y, ridge=ridge)
        return True
