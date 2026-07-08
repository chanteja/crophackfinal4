"""
foundation/model.py — the FoundationModel (one shared representation, many domains).

Unifies the encoder, the per-domain adapters, the retrieval index and continual
improvement behind one object:

    embed(input)                     the shared embedding
    predict(input, domain)           a single domain
    predict_all(input)               all seven domains at once
    retrieve(input)                  similar farms + their outcomes
    predict_augmented(input, domain) model ⊕ retrieved-neighbour outcomes
    register_adapter(name)           add a NEW domain on the frozen encoder
    observe(key, input, outcomes)    remember + continually improve

This is the single agricultural intelligence surface the rest of the platform
consumes; the disconnected per-domain models are gone.
"""

from __future__ import annotations

from typing import Any, Optional

from foundation.adapters import DomainAdapter
from foundation.continual import ContinualImprover
from foundation.encoder import FoundationEncoder
from foundation.retrieval import EmbeddingIndex
from foundation.schema import DOMAIN_RANGE, DOMAINS, FoundationInput, vectorize


class FoundationModel:
    def __init__(self, encoder: FoundationEncoder) -> None:
        self.encoder = encoder
        self.index = EmbeddingIndex()
        self.adapters: dict[str, DomainAdapter] = {}
        hi = encoder.head_init()
        for i, d in enumerate(DOMAINS):                 # warm-start built-in domains
            self.adapters[d] = DomainAdapter(d, encoder.H).init_from_head(
                hi["Wt"][:, i], hi["bt"][i], hi["y_mean"][i], hi["y_std"][i])
        self.improver = ContinualImprover(self)

    # ── representation ────────────────────────────────────────────────────
    def embed(self, inp: FoundationInput) -> list[float]:
        return self.encoder.encode([vectorize(inp)])[0].tolist()

    # ── multi-task prediction ─────────────────────────────────────────────
    def adapter(self, domain: str) -> Optional[DomainAdapter]:
        return self.adapters.get(domain)

    @staticmethod
    def _clamp(domain: str, v: float) -> float:
        lo, hi = DOMAIN_RANGE.get(domain, (float("-inf"), float("inf")))
        return max(lo, min(hi, v))

    def predict(self, inp: FoundationInput, domain: str) -> Optional[float]:
        ad = self.adapters.get(domain)
        return round(self._clamp(domain, ad.predict_one(self.embed(inp)), ), 4) if ad else None

    def predict_all(self, inp: FoundationInput) -> dict[str, float]:
        z = self.embed(inp)
        return {d: round(self._clamp(d, ad.predict_one(z)), 4)
                for d, ad in self.adapters.items()}

    # ── retrieval ─────────────────────────────────────────────────────────
    def retrieve(self, inp: FoundationInput, k: int = 8, **kw) -> list[dict[str, Any]]:
        return self.index.query(self.embed(inp), k=k, **kw)

    def predict_augmented(self, inp: FoundationInput, domain: str, *,
                          alpha: float = 0.4, k: int = 8) -> dict[str, Any]:
        """Blend the adapter prediction with similar farms' realised outcomes."""
        z = self.embed(inp)
        model_pred = self.adapters[domain].predict_one(z)
        neigh_prior = self.index.outcome_prior(z, domain, k=k)
        if neigh_prior is None:
            final = model_pred
        else:
            final = (1 - alpha) * model_pred + alpha * neigh_prior
        return {"domain": domain, "model": round(model_pred, 4),
                "retrieved": neigh_prior, "prediction": round(final, 4)}

    # ── adapters (add a NEW domain on the frozen encoder) ─────────────────
    def register_adapter(self, name: str) -> DomainAdapter:
        ad = DomainAdapter(name, self.encoder.H)
        self.adapters[name] = ad
        return ad

    def fit_adapter(self, name: str, inputs: list[FoundationInput],
                    targets: list[float], ridge: float = 1.0) -> DomainAdapter:
        ad = self.adapters.get(name) or self.register_adapter(name)
        Z = [self.embed(i) for i in inputs]
        return ad.fit(Z, targets, ridge=ridge)

    # ── continual improvement + memory ────────────────────────────────────
    def observe(self, key: str, inp: FoundationInput,
                outcomes: dict[str, float]) -> dict[str, float]:
        self.index.add(key, self.embed(inp),
                       meta={"crop": inp.crop, "stage": inp.stage}, outcome=outcomes)
        return self.improver.ingest(inp, outcomes)

    def rolling_error(self, domain: str) -> Optional[float]:
        return self.improver.rolling_error(domain)

    def info(self) -> dict[str, Any]:
        return {"domains": list(self.adapters.keys()),
                "embedding_dim": self.encoder.H, "input_dim": self.encoder.D,
                "memory_size": len(self.index),
                "adapter_updates": {d: a.n_updates for d, a in self.adapters.items()}}
