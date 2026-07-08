"""
enterprise/audit/audit_log.py — append-only, hash-chained audit log.

Every privileged action is recorded as an immutable entry linked to the previous
one by a SHA-256 hash (a per-tenant blockchain-of-one). Any later tampering —
edit, delete, or reorder — breaks the chain and is caught by ``verify``. This is
the evidentiary backbone for security reviews and compliance audits.
"""

from __future__ import annotations

import hashlib
from typing import Any, Optional

from enterprise.repository import AuditEntry, InMemoryEnterpriseRepo


def _hash(prev: str, e: AuditEntry) -> str:
    payload = f"{prev}|{e.tenant_id}|{e.actor}|{e.action}|{e.resource}|{e.result}|{e.ts}"
    return hashlib.sha256(payload.encode()).hexdigest()


class AuditLog:
    def __init__(self, repo: InMemoryEnterpriseRepo) -> None:
        self.repo = repo

    def _last_hash(self, tenant_id: str) -> str:
        entries = self.repo.audit_for(tenant_id)
        return entries[-1].hash if entries else ""

    def record(self, *, tenant_id: str, actor: str, action: str, resource: str,
               result: str = "success", detail: Optional[dict] = None) -> AuditEntry:
        prev = self._last_hash(tenant_id)
        e = AuditEntry(tenant_id=tenant_id, actor=actor, action=action,
                       resource=resource, result=result, detail=detail or {},
                       prev_hash=prev)
        e.hash = _hash(prev, e)
        return self.repo.append_audit(e)

    def verify(self, tenant_id: str) -> dict[str, Any]:
        """Recompute the chain; report the first break (tamper detection)."""
        prev = ""
        for i, e in enumerate(self.repo.audit_for(tenant_id)):
            if e.prev_hash != prev or e.hash != _hash(prev, e):
                return {"intact": False, "broken_at": i, "entry_id": e.id}
            prev = e.hash
        return {"intact": True, "entries": len(self.repo.audit_for(tenant_id))}

    def query(self, tenant_id: str, *, action: Optional[str] = None,
              actor: Optional[str] = None) -> list[AuditEntry]:
        return [e for e in self.repo.audit_for(tenant_id)
                if (action is None or e.action == action)
                and (actor is None or e.actor == actor)]
