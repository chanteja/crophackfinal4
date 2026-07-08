"""
enterprise/api/routes.py — /api/v1/enterprise/* admin control plane (additive).

Provision tenants, manage keys and orgs, read audit/billing/analytics/SLA/fleet,
run compliance DSARs, and export metrics. These routes are themselves protected
by the enterprise gateway (enforced-prefix), so only authenticated tenants reach
them. No existing product endpoint is touched.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from enterprise.api.deps import get_platform

router = APIRouter(prefix="/api/v1/enterprise", tags=["enterprise"])


class ProvisionIn(BaseModel):
    name: str
    plan: str = "starter"
    owner_email: str = ""


@router.post("/tenants")
async def provision(body: ProvisionIn):
    p = get_platform()
    out = p.provision_tenant(body.name, plan=body.plan, owner_email=body.owner_email)
    return {"tenant_id": out["tenant"].id, "name": out["tenant"].name,
            "plan": out["tenant"].plan, "root_org_id": out["root_org"].id,
            "owner_id": out["owner"].id, "api_key": out["api_key"],
            "note": "store the api_key now — it is shown only once"}


@router.get("/tenants/{tenant_id}")
async def tenant(tenant_id: str):
    p = get_platform()
    t = p.repo.tenants.get(tenant_id)
    if not t:
        return {"tenant_id": tenant_id, "found": False}
    return {"tenant_id": t.id, "name": t.name, "plan": t.plan, "status": t.status,
            "orgs": len(p.repo.tenant_orgs(tenant_id))}


class OrgIn(BaseModel):
    name: str
    parent_id: Optional[str] = None
    kind: str = "org"


@router.post("/tenants/{tenant_id}/orgs")
async def create_org(tenant_id: str, body: OrgIn):
    o = get_platform().hierarchy.create(tenant_id, body.name,
                                        parent_id=body.parent_id, kind=body.kind)
    return {"org_id": o.id, "name": o.name, "path": o.path, "parent_id": o.parent_id}


class KeyIn(BaseModel):
    label: str = ""
    plan: str = "starter"


@router.post("/tenants/{tenant_id}/keys")
async def issue_key(tenant_id: str, body: KeyIn):
    raw, key = get_platform().security.issue_key(tenant_id, label=body.label, plan=body.plan)
    return {"api_key": raw, "key_id": key.id, "note": "shown only once"}


@router.get("/tenants/{tenant_id}/audit")
async def audit(tenant_id: str, action: Optional[str] = None):
    p = get_platform()
    return {"entries": [{"actor": e.actor, "action": e.action, "resource": e.resource,
                         "result": e.result, "ts": e.ts}
                        for e in p.audit.query(tenant_id, action=action)],
            "integrity": p.audit.verify(tenant_id)}


@router.get("/tenants/{tenant_id}/analytics")
async def analytics(tenant_id: str):
    return get_platform().analytics.tenant_summary(tenant_id)


@router.get("/tenants/{tenant_id}/usage")
async def usage(tenant_id: str):
    p = get_platform()
    return {"totals": p.billing.usage_totals(tenant_id)}


@router.post("/tenants/{tenant_id}/invoice")
async def invoice(tenant_id: str, period: str = "current"):
    inv = get_platform().invoice(tenant_id, period)
    return {"invoice_id": inv.id, "period": inv.period, "total": inv.total,
            "currency": inv.currency, "line_items": inv.line_items}


@router.get("/tenants/{tenant_id}/fleet")
async def fleet(tenant_id: str):
    return get_platform().fleet.evaluate(tenant_id)


class NodeIn(BaseModel):
    kind: str
    name: str
    org_id: Optional[str] = None


@router.post("/tenants/{tenant_id}/fleet")
async def register_node(tenant_id: str, body: NodeIn):
    n = get_platform().fleet.register(tenant_id, body.kind, body.name, org_id=body.org_id)
    return {"node_id": n.id, "kind": n.kind, "name": n.name}


@router.post("/fleet/{node_id}/heartbeat")
async def heartbeat(node_id: str, status: str = "healthy"):
    return {"ok": get_platform().fleet.heartbeat(node_id, status=status)}


@router.post("/tenants/{tenant_id}/dsar/export")
async def dsar_export(tenant_id: str, subject_id: str):
    return get_platform().compliance.export_subject(subject_id)


@router.post("/tenants/{tenant_id}/dsar/erase")
async def dsar_erase(tenant_id: str, subject_id: str):
    p = get_platform()
    result = p.compliance.erase_subject(subject_id)
    p.audit.record(tenant_id=tenant_id, actor="compliance", action="dsar.erase",
                   resource=subject_id, detail=result)
    return {"erased": result}


@router.get("/sla")
async def sla():
    p = get_platform()
    return {"reports": [p.sla.report(ep) for ep in p.sla._w],
            "breaches": p.sla.breaches()}


@router.get("/health")
async def health():
    return get_platform().obs.health()


@router.get("/metrics", response_class=PlainTextResponse)
async def metrics():
    return get_platform().obs.prometheus()
