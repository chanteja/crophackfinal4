"""
enterprise/service.py — EnterprisePlatform composition root.

Wires every enterprise subsystem over one repository and exposes high-level
control-plane operations (provision a tenant with an owner, root org and API key;
run the gateway pipeline; produce invoices, analytics, SLA and fleet views). This
is the single object the middleware and admin API talk to.
"""

from __future__ import annotations

from typing import Any, Optional

from enterprise.analytics import Analytics
from enterprise.audit import AuditLog
from enterprise.billing import Billing
from enterprise.compliance import Compliance
from enterprise.fleet import FleetManager
from enterprise.gateway import ApiGateway, RateLimiter
from enterprise.observability import Observability
from enterprise.rbac import RBAC
from enterprise.repository import (InMemoryEnterpriseRepo, Membership, Tenant, User)
from enterprise.security import Security
from enterprise.sla import SLAMonitor, SLO
from enterprise.tenancy import OrgHierarchy


class EnterprisePlatform:
    def __init__(self, repo: Optional[InMemoryEnterpriseRepo] = None) -> None:
        self.repo = repo or InMemoryEnterpriseRepo()
        self.hierarchy = OrgHierarchy(self.repo)
        self.rbac = RBAC(self.repo, self.hierarchy)
        self.audit = AuditLog(self.repo)
        self.security = Security(self.repo)
        self.compliance = Compliance()
        self.billing = Billing(self.repo)
        self.analytics = Analytics(self.repo, self.hierarchy)
        self.sla = SLAMonitor()
        self.obs = Observability()
        self.fleet = FleetManager(self.repo)
        self.rate_limiter = RateLimiter()
        self.gateway = ApiGateway(security=self.security, rate_limiter=self.rate_limiter,
                                  billing=self.billing, sla=self.sla, audit=self.audit,
                                  observability=self.obs)

    # ── provisioning ──────────────────────────────────────────────────────
    def provision_tenant(self, name: str, *, plan: str = "starter",
                         owner_email: str = "") -> dict[str, Any]:
        t = self.repo.add_tenant(Tenant(name=name, plan=plan))
        root = self.hierarchy.create(t.id, name)
        owner = self.repo.add_user(User(tenant_id=t.id, email=owner_email or f"owner@{name}"))
        self.repo.add_membership(Membership(user_id=owner.id, org_id=root.id, role="owner"))
        raw_key, key = self.security.issue_key(t.id, label="default", plan=plan)
        self.audit.record(tenant_id=t.id, actor="system", action="tenant.provision",
                          resource=t.id, detail={"plan": plan})
        return {"tenant": t, "root_org": root, "owner": owner,
                "api_key": raw_key, "api_key_id": key.id}

    def tenant_status(self, tenant_id: str) -> Optional[str]:
        t = self.repo.tenants.get(tenant_id)
        return t.status if t else None

    # ── request handling (used by middleware) ─────────────────────────────
    def gateway_check(self, *, api_key: Optional[str], path: str, method: str = "GET",
                      ip: str = "") -> Any:
        key = self.security.authenticate(api_key) if api_key else None
        status = self.tenant_status(key.tenant_id) if key else None
        allowlist = None
        if key:
            t = self.repo.tenants.get(key.tenant_id)
            allowlist = (t.settings or {}).get("ip_allowlist") if t else None
        return self.gateway.handle(api_key=api_key, path=path, method=method, ip=ip,
                                   allowlist=allowlist, tenant_status=status)

    def observe(self, *, endpoint: str, tenant_id: Optional[str], latency_ms: float,
                ok: bool) -> None:
        self.gateway.observe_response(endpoint=endpoint, tenant_id=tenant_id,
                                      latency_ms=latency_ms, ok=ok)

    def invoice(self, tenant_id: str, period: str) -> Any:
        t = self.repo.tenants.get(tenant_id)
        return self.billing.generate_invoice(tenant_id, t.plan if t else "starter", period)
