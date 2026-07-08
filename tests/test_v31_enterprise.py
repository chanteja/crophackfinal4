"""
tests/test_v31_enterprise.py — V31 Enterprise Platform test suite.

Pure-logic, no DB / no network. Covers all thirteen enterprise capabilities and,
critically, verifies the enterprise layer is ADDITIVE: existing endpoints without
an API key pass through unchanged.

Run: pytest tests/test_v31_enterprise.py -q
"""

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from enterprise.audit import AuditLog
from enterprise.billing import Billing, PLANS
from enterprise.compliance import Compliance
from enterprise.fleet import FleetManager
from enterprise.gateway import RateLimiter, PLAN_LIMITS
from enterprise.middleware import process
from enterprise.observability import Observability
from enterprise.rbac import RBAC, permission_match
from enterprise.repository import (InMemoryEnterpriseRepo, Membership, Tenant, User)
from enterprise.security import Security
from enterprise.service import EnterprisePlatform
from enterprise.sla import SLAMonitor, SLO
from enterprise.tenancy import OrgHierarchy, TenantContext


# ── multi-tenancy + isolation ────────────────────────────────────────────────

def test_tenant_data_isolation():
    ctx = TenantContext(tenant_id="t1")
    assert ctx.owns({"tenant_id": "t1"}) and not ctx.owns({"tenant_id": "t2"})
    assert ctx.stamp({"x": 1})["tenant_id"] == "t1"
    with pytest.raises(PermissionError):
        ctx.enforce({"tenant_id": "t2"})


def test_org_hierarchy_paths_and_subtree():
    r = InMemoryEnterpriseRepo(); t = r.add_tenant(Tenant(name="C"))
    h = OrgHierarchy(r)
    india = h.create(t.id, "India")
    south = h.create(t.id, "South", parent_id=india.id)
    wgl = h.create(t.id, "Warangal", parent_id=south.id)
    assert wgl.path == "/India/South/Warangal"
    assert {o.name for o in h.descendants(india.id)} == {"South", "Warangal"}
    assert h.is_ancestor(india.id, wgl.id) and not h.is_ancestor(wgl.id, india.id)


# ── RBAC ─────────────────────────────────────────────────────────────────────

def test_permission_wildcards():
    assert permission_match("*", "billing:read")
    assert permission_match("decision:*", "decision:write")
    assert not permission_match("decision:*", "billing:read")


def test_rbac_org_inheritance():
    r = InMemoryEnterpriseRepo(); t = r.add_tenant(Tenant(name="C"))
    h = OrgHierarchy(r)
    india = h.create(t.id, "India"); wgl = h.create(t.id, "Warangal", parent_id=india.id)
    admin = r.add_user(User(tenant_id=t.id, email="a"))
    r.add_membership(Membership(user_id=admin.id, org_id=india.id, role="admin"))
    rbac = RBAC(r, h)
    assert rbac.allowed(admin.id, wgl.id, "fleet:manage")     # inherits down
    assert rbac.allowed(admin.id, wgl.id, "decision:read")    # via decision:*
    assert not rbac.allowed(admin.id, wgl.id, "billing:manage")
    viewer = r.add_user(User(tenant_id=t.id, email="v"))
    r.add_membership(Membership(user_id=viewer.id, org_id=wgl.id, role="viewer"))
    assert not rbac.allowed(viewer.id, india.id, "decision:read")   # no upward inherit


# ── audit (hash chain) ───────────────────────────────────────────────────────

def test_audit_hash_chain_detects_tampering():
    r = InMemoryEnterpriseRepo(); al = AuditLog(r)
    al.record(tenant_id="t1", actor="a", action="x", resource="r1")
    al.record(tenant_id="t1", actor="a", action="y", resource="r2")
    assert al.verify("t1")["intact"]
    r.audit[0].resource = "TAMPERED"
    assert not al.verify("t1")["intact"]


# ── security ─────────────────────────────────────────────────────────────────

def test_api_keys_hashed_and_revocable():
    r = InMemoryEnterpriseRepo(); sec = Security(r)
    raw, key = sec.issue_key("t1", plan="pro")
    assert raw not in key.key_hash                    # stored only as hash
    assert sec.authenticate(raw).plan == "pro"
    assert sec.authenticate("cd_wrong") is None
    sec.revoke_key(key.key_hash)
    assert sec.authenticate(raw) is None


def test_ip_allowlist_and_redaction():
    assert Security.ip_allowed("1.2.3.4", None)                 # no list → allow
    assert not Security.ip_allowed("9.9.9.9", ["1.2.3.4"])
    assert "REDACTED" in Security.redact("key cd_abcdefghijklmno")


# ── rate limiting ────────────────────────────────────────────────────────────

def test_rate_limit_token_bucket():
    t = [0.0]; rl = RateLimiter(clock=lambda: t[0])
    allowed = sum(rl.check("k", "trial").allowed for _ in range(25))
    assert allowed == PLAN_LIMITS["trial"] == 20
    assert rl.check("k", "trial").retry_after_s > 0
    t[0] += 60
    assert rl.check("k", "trial").allowed                       # refilled


# ── SLA ──────────────────────────────────────────────────────────────────────

def test_sla_breach_and_error_budget():
    sla = SLAMonitor(); sla.define(SLO("/e", target_p95_ms=250, availability=0.99))
    for i in range(100):
        sla.record("/e", 200 + i, ok=(i % 40 != 0))            # rising latency + failures
    rep = sla.report("/e")
    assert rep["breach"] and rep["error_budget_consumed"] > 1.0
    assert rep["p95_ms"] >= rep["p50_ms"]


# ── billing ──────────────────────────────────────────────────────────────────

def test_billing_quota_and_invoice_overage():
    r = InMemoryEnterpriseRepo(); r.add_tenant(Tenant(name="C"))
    b = Billing(r)
    for _ in range(120000):
        b.meter("t1", "api_call")
    assert not b.within_quota("t1", "starter", "api_call")     # 120k > 100k included
    inv = b.generate_invoice("t1", "starter", "2026-07")
    # base 50000 + 20000 overage * 0.05 = 51000
    assert inv.total == pytest.approx(51000.0, abs=1)


# ── analytics ────────────────────────────────────────────────────────────────

def test_analytics_hierarchy_rollup():
    r = InMemoryEnterpriseRepo(); t = r.add_tenant(Tenant(name="C"))
    h = OrgHierarchy(r); root = h.create(t.id, "India"); child = h.create(t.id, "S", parent_id=root.id)
    b = Billing(r)
    b.meter(t.id, "decision", org_id=root.id); b.meter(t.id, "decision", org_id=child.id)
    from enterprise.analytics import Analytics
    roll = Analytics(r, h).org_rollup(t.id, root.id, metric="decision")
    assert roll["total"] == 2 and roll["subtree_orgs"] == 2


# ── observability ────────────────────────────────────────────────────────────

def test_observability_metrics_and_health():
    o = Observability()
    o.incr("req"); o.incr("req"); o.observe("lat", 100); o.observe("lat", 300)
    o.set_health("db", True); o.set_health("redis", False)
    assert o.health()["status"] == "degraded"
    assert o.histogram_summary("lat")["count"] == 2
    assert "req 2.0" in o.prometheus()


# ── fleet ────────────────────────────────────────────────────────────────────

def test_fleet_heartbeat_and_stale_offline():
    r = InMemoryEnterpriseRepo(); r.add_tenant(Tenant(name="C"))
    fm = FleetManager(r)
    n = fm.register("t1", "onnx_worker", "w1")
    fm.heartbeat(n.id, now=1000)
    assert fm.status("t1")["by_status"]["healthy"] == 1
    st = fm.evaluate("t1", now=1000 + 300, stale_seconds=120)
    assert st["by_status"].get("offline") == 1 and "w1" in st["unhealthy"]


# ── compliance ───────────────────────────────────────────────────────────────

def test_compliance_dsar_and_residency():
    c = Compliance()
    c.register_source("decisions", exporter=lambda s: [{"subject": s}],
                      eraser=lambda s: 3)
    assert c.export_subject("f1")["decisions"] == [{"subject": "f1"}]
    assert c.erase_subject("f1")["decisions"] == 3
    assert c.residency_ok("IN", "IN") and not c.residency_ok("IN", "US")
    c.set_consent("f1", "marketing", True)
    assert c.has_consent("f1", "marketing") and not c.has_consent("f1", "share")


def test_compliance_retention_expiry():
    c = Compliance(); c.set_policy("audit", retain_days=30)
    now = 1_000_000_000.0
    old = [{"ts": now - 40 * 86400}]; fresh = [{"ts": now - 5 * 86400}]
    assert c.expired("audit", old, now=now) == old
    assert c.expired("audit", fresh, now=now) == []


# ── gateway + provisioning ───────────────────────────────────────────────────

def test_provision_and_gateway_pipeline():
    p = EnterprisePlatform()
    prov = p.provision_tenant("Acme", plan="pro")
    key = prov["api_key"]
    # owner has owner role on root org
    assert p.rbac.allowed(prov["owner"].id, prov["root_org"].id, "anything:goes")
    ok = p.gateway_check(api_key=key, path="/api/v1/decision/irrigation")
    assert ok.allowed and ok.context.tenant_id == prov["tenant"].id
    bad = p.gateway_check(api_key="cd_nope", path="/api/v1/enterprise/tenants")
    assert not bad.allowed and bad.status == 401


def test_suspended_tenant_blocked():
    p = EnterprisePlatform()
    prov = p.provision_tenant("Acme")
    p.repo.tenants[prov["tenant"].id].status = "suspended"
    d = p.gateway_check(api_key=prov["api_key"], path="/api/v1/decision/irrigation")
    assert not d.allowed and d.status == 403


# ── THE CONSTRAINT: existing APIs are NOT changed ────────────────────────────

def test_existing_apis_pass_through_unchanged():
    p = EnterprisePlatform()
    # existing product endpoint, no API key → passthrough, NOT enforced
    d = process(p, path="/api/v1/decision/irrigation", method="POST",
                api_key=None, ip="1.2.3.4")
    assert d["enforce"] is False and d["allowed"] is True
    # telephony webhook exempt even conceptually
    w = process(p, path="/api/v1/ivr/incoming", method="POST", api_key=None, ip="")
    assert w["enforce"] is False
    # enterprise routes DO require a key
    e = process(p, path="/api/v1/enterprise/tenants", method="GET",
                api_key=None, ip="")
    assert e["enforce"] is True and e["allowed"] is False and e["status"] == 401
