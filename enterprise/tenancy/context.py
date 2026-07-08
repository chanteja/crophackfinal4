"""
enterprise/tenancy/context.py — the per-request tenant context + data isolation.

Every request carries a TenantContext (tenant, org, user, plan) resolved by the
gateway from the API key / headers. ``scope_filter`` is the isolation primitive:
it stamps/verifies the tenant on any record so one tenant can never read or write
another's data. This is the backbone of multi-tenancy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class TenantContext:
    tenant_id: str
    plan: str = "starter"
    user_id: Optional[str] = None
    org_id: Optional[str] = None
    api_key_id: Optional[str] = None
    roles: list[str] = None                # populated by RBAC

    def __post_init__(self):
        if self.roles is None:
            self.roles = []

    # ── data isolation ────────────────────────────────────────────────────
    def owns(self, record: Any) -> bool:
        tid = getattr(record, "tenant_id", None) if not isinstance(record, dict) \
            else record.get("tenant_id")
        return tid == self.tenant_id

    def stamp(self, record: dict) -> dict:
        record = dict(record)
        record["tenant_id"] = self.tenant_id
        return record

    def enforce(self, record: Any) -> None:
        if not self.owns(record):
            raise PermissionError("cross-tenant access denied")
