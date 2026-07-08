"""
enterprise/compliance/compliance.py — retention, residency, DSAR, consent.

Enterprise deployments must honour data-protection obligations. This module
provides: per-category retention policies (what to purge, when), data-residency
enforcement (a tenant's data must stay in its region), consent tracking, and
Data-Subject-Access-Request handlers (export / erase a subject across pluggable
data sources). Every action is designed to be audited.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class RetentionPolicy:
    category: str                          # e.g. "audit", "usage", "raw_images"
    retain_days: int


class Compliance:
    def __init__(self) -> None:
        self.policies: dict[str, RetentionPolicy] = {}
        self._consent: dict[tuple[str, str], bool] = {}     # (subject, purpose) -> bool
        self._exporters: dict[str, Callable[[str], list]] = {}
        self._erasers: dict[str, Callable[[str], int]] = {}

    # ── retention ─────────────────────────────────────────────────────────
    def set_policy(self, category: str, retain_days: int) -> None:
        self.policies[category] = RetentionPolicy(category, retain_days)

    def expired(self, category: str, records: list, *, ts_attr: str = "ts",
                now: Optional[float] = None) -> list:
        now = now if now is not None else time.time()
        pol = self.policies.get(category)
        if not pol:
            return []
        cutoff = now - pol.retain_days * 86400
        return [r for r in records
                if (getattr(r, ts_attr, None) or (r.get(ts_attr) if isinstance(r, dict) else 0)) < cutoff]

    # ── residency ─────────────────────────────────────────────────────────
    @staticmethod
    def residency_ok(tenant_region: str, processing_region: str) -> bool:
        return tenant_region == processing_region

    # ── consent ───────────────────────────────────────────────────────────
    def set_consent(self, subject_id: str, purpose: str, granted: bool) -> None:
        self._consent[(subject_id, purpose)] = granted

    def has_consent(self, subject_id: str, purpose: str) -> bool:
        return self._consent.get((subject_id, purpose), False)

    # ── DSAR (data subject access requests) ───────────────────────────────
    def register_source(self, name: str, *, exporter: Callable[[str], list],
                        eraser: Callable[[str], int]) -> None:
        self._exporters[name] = exporter
        self._erasers[name] = eraser

    def export_subject(self, subject_id: str) -> dict[str, Any]:
        return {name: fn(subject_id) for name, fn in self._exporters.items()}

    def erase_subject(self, subject_id: str) -> dict[str, int]:
        return {name: fn(subject_id) for name, fn in self._erasers.items()}
