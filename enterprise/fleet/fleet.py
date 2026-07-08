"""
enterprise/fleet/fleet.py — fleet management for devices / edge nodes.

Enterprise deployments run a fleet: IVR lines, sensor gateways, self-hosted ONNX
inference workers, edge boxes. This manages their registration, heartbeats,
health (auto-offline when heartbeats go stale), and assignment to organizations —
so an operator sees, per org, what's healthy and what needs attention.
"""

from __future__ import annotations

import time
from collections import Counter
from typing import Any, Optional

from enterprise.repository import FleetNode, InMemoryEnterpriseRepo

STALE_SECONDS = 120.0


class FleetManager:
    def __init__(self, repo: InMemoryEnterpriseRepo) -> None:
        self.repo = repo

    def register(self, tenant_id: str, kind: str, name: str, *,
                 org_id: Optional[str] = None, meta: Optional[dict] = None
                 ) -> FleetNode:
        return self.repo.add_node(FleetNode(tenant_id=tenant_id, kind=kind, name=name,
                                           org_id=org_id, meta=meta or {},
                                           status="unknown"))

    def heartbeat(self, node_id: str, *, status: str = "healthy",
                  now: Optional[float] = None) -> bool:
        n = self.repo.fleet.get(node_id)
        if not n:
            return False
        n.last_heartbeat = now if now is not None else time.time()
        n.status = status
        return True

    def evaluate(self, tenant_id: str, *, now: Optional[float] = None,
                 stale_seconds: float = STALE_SECONDS) -> dict[str, Any]:
        now = now if now is not None else time.time()
        for n in self.repo.tenant_nodes(tenant_id):
            if n.last_heartbeat and (now - n.last_heartbeat) > stale_seconds:
                n.status = "offline"                      # heartbeat went stale
        return self.status(tenant_id)

    def status(self, tenant_id: str, *, org_id: Optional[str] = None) -> dict[str, Any]:
        nodes = self.repo.tenant_nodes(tenant_id)
        if org_id:
            nodes = [n for n in nodes if n.org_id == org_id]
        by_status = Counter(n.status for n in nodes)
        by_kind = Counter(n.kind for n in nodes)
        return {"tenant_id": tenant_id, "total": len(nodes),
                "by_status": dict(by_status), "by_kind": dict(by_kind),
                "unhealthy": [n.name for n in nodes if n.status in ("offline", "degraded")]}

    def assign(self, node_id: str, org_id: str) -> bool:
        n = self.repo.fleet.get(node_id)
        if n:
            n.org_id = org_id
            return True
        return False
