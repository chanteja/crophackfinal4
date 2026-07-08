"""
enterprise/repository.py — enterprise record types + in-memory backend.

All control-plane state (tenants, orgs, users, memberships, API keys, audit
entries, usage, invoices, fleet nodes) is tenant-scoped by construction. The
in-memory backend makes the whole enterprise layer testable with zero
infrastructure; a Postgres adapter mirrors the surface (migration 016).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional


def _id() -> str:
    return uuid.uuid4().hex[:16]


@dataclass
class Tenant:
    name: str
    plan: str = "starter"
    status: str = "active"                 # active | suspended
    data_residency: str = "IN"
    settings: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=_id)
    created_at: float = field(default_factory=time.time)


@dataclass
class Organization:
    tenant_id: str
    name: str
    parent_id: Optional[str] = None
    kind: str = "org"                      # org | region | team
    path: str = ""                         # materialized path "/root/child"
    id: str = field(default_factory=_id)


@dataclass
class User:
    tenant_id: str
    email: str
    name: str = ""
    id: str = field(default_factory=_id)


@dataclass
class Membership:
    user_id: str
    org_id: str
    role: str                              # owner | admin | operator | analyst | viewer
    id: str = field(default_factory=_id)


@dataclass
class ApiKey:
    tenant_id: str
    key_hash: str
    label: str = ""
    plan: str = "starter"
    scopes: list[str] = field(default_factory=list)
    active: bool = True
    id: str = field(default_factory=_id)


@dataclass
class AuditEntry:
    tenant_id: str
    actor: str
    action: str
    resource: str
    result: str = "success"
    detail: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)
    prev_hash: str = ""
    hash: str = ""
    id: str = field(default_factory=_id)


@dataclass
class UsageRecord:
    tenant_id: str
    metric: str                            # api_call | decision | inference ...
    quantity: float = 1.0
    org_id: Optional[str] = None
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=_id)


@dataclass
class Invoice:
    tenant_id: str
    period: str
    line_items: list[dict] = field(default_factory=list)
    total: float = 0.0
    currency: str = "INR"
    status: str = "draft"
    id: str = field(default_factory=_id)


@dataclass
class FleetNode:
    tenant_id: str
    kind: str                              # ivr_line | sensor_gateway | onnx_worker | edge
    name: str
    status: str = "unknown"                # healthy | degraded | offline | unknown
    org_id: Optional[str] = None
    last_heartbeat: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=_id)


class InMemoryEnterpriseRepo:
    def __init__(self) -> None:
        self.tenants: dict[str, Tenant] = {}
        self.orgs: dict[str, Organization] = {}
        self.users: dict[str, User] = {}
        self.memberships: list[Membership] = []
        self.api_keys: dict[str, ApiKey] = {}          # key_hash -> ApiKey
        self.audit: list[AuditEntry] = []
        self.usage: list[UsageRecord] = []
        self.invoices: list[Invoice] = []
        self.fleet: dict[str, FleetNode] = {}

    # tenants / orgs
    def add_tenant(self, t: Tenant) -> Tenant:
        self.tenants[t.id] = t; return t

    def add_org(self, o: Organization) -> Organization:
        self.orgs[o.id] = o; return o

    def org_children(self, org_id: str) -> list[Organization]:
        return [o for o in self.orgs.values() if o.parent_id == org_id]

    def tenant_orgs(self, tenant_id: str) -> list[Organization]:
        return [o for o in self.orgs.values() if o.tenant_id == tenant_id]

    # users / memberships
    def add_user(self, u: User) -> User:
        self.users[u.id] = u; return u

    def add_membership(self, m: Membership) -> Membership:
        self.memberships.append(m); return m

    def user_memberships(self, user_id: str) -> list[Membership]:
        return [m for m in self.memberships if m.user_id == user_id]

    # api keys
    def add_api_key(self, k: ApiKey) -> ApiKey:
        self.api_keys[k.key_hash] = k; return k

    def get_api_key(self, key_hash: str) -> Optional[ApiKey]:
        return self.api_keys.get(key_hash)

    # audit
    def append_audit(self, e: AuditEntry) -> AuditEntry:
        self.audit.append(e); return e

    def audit_for(self, tenant_id: str) -> list[AuditEntry]:
        return [e for e in self.audit if e.tenant_id == tenant_id]

    # usage / invoices
    def add_usage(self, u: UsageRecord) -> None:
        self.usage.append(u)

    def usage_for(self, tenant_id: str, *, since: float = 0.0) -> list[UsageRecord]:
        return [u for u in self.usage if u.tenant_id == tenant_id and u.ts >= since]

    def add_invoice(self, inv: Invoice) -> Invoice:
        self.invoices.append(inv); return inv

    # fleet
    def add_node(self, n: FleetNode) -> FleetNode:
        self.fleet[n.id] = n; return n

    def tenant_nodes(self, tenant_id: str) -> list[FleetNode]:
        return [n for n in self.fleet.values() if n.tenant_id == tenant_id]
