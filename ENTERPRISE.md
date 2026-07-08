# ENTERPRISE PLATFORM — CropDoctor V31

> Enterprise software, added without touching the product. A request middleware
> wraps the existing app and a new admin control-plane exposes tenancy, RBAC,
> audit, billing, SLA, fleet, security, compliance and observability. **No
> existing API is changed** — enterprise controls are opt-in via API key or the
> `/api/v1/enterprise` prefix.

Fully additive over V1–V30.

---

## 1. Non-breaking by design

The `EnterpriseMiddleware` runs on every request but:

- **always observes** (latency, metrics, SLA);
- **enforces** authn / tenant-status / IP-allowlist / rate-limit **only** when a
  request opts in — it carries an `X-API-Key`, or targets `/api/v1/enterprise`;
- **passes through untouched** existing product endpoints called without a key,
  and exempts telephony/webhooks (`/api/v1/ivr`, `/api/v1/webhooks`), health,
  docs and metrics.

Wiring in `main.py` is guarded so a failure can never stop the app from starting.
`test_existing_apis_pass_through_unchanged` proves an existing endpoint with no
key is not enforced, while an enterprise route requires one.

---

## 2. The thirteen capabilities

| Capability | Module | Highlights |
|---|---|---|
| **Multi-tenancy** | `tenancy/context.py` | `TenantContext` + `owns`/`stamp`/`enforce` data isolation |
| **Organization hierarchy** | `tenancy/hierarchy.py` | tree per tenant, materialized paths, subtree queries |
| **RBAC** | `rbac/` | roles→permissions, wildcards, **org-inherited** checks (role at a parent org applies to its subtree) |
| **Audit logs** | `audit/` | append-only, **hash-chained**, tamper-evident (`verify` finds the break) |
| **Security** | `security/` | API keys stored only as salted hashes, constant-time auth, revoke, IP allowlist, secret redaction |
| **Compliance** | `compliance/` | retention policies, data residency, consent, **DSAR** export/erase |
| **API gateway** | `gateway/api_gateway.py` | authn → tenant → IP → rate-limit → meter → SLA pipeline |
| **Rate limiting** | `gateway/rate_limit.py` | per-tenant **token bucket** by plan, `Retry-After` |
| **SLA monitoring** | `sla/` | SLOs, p50/p95/p99, availability, **error budget**, breach detection |
| **Billing** | `billing/` | plans, metering, quotas, invoices with overage |
| **Analytics** | `analytics/` | per-tenant/org usage, **hierarchy rollups**, timeseries |
| **Observability** | `observability/` | counters/gauges/histograms, **Prometheus export**, health, JSON logs |
| **Fleet management** | `fleet/` | register/heartbeat edge nodes, **auto-offline** on stale, org assignment |

---

## 3. Provisioning a tenant

`EnterprisePlatform.provision_tenant("Acme", plan="pro")` creates the tenant, a
root organization, an owner user with the `owner` role, and a first API key
(shown once). From there:

```
POST /api/v1/enterprise/tenants                → provision (returns api_key once)
POST /api/v1/enterprise/tenants/{id}/orgs      → build the org hierarchy
POST /api/v1/enterprise/tenants/{id}/keys      → issue scoped keys
GET  /api/v1/enterprise/tenants/{id}/audit     → audit log + integrity check
GET  /api/v1/enterprise/tenants/{id}/analytics → usage analytics
POST /api/v1/enterprise/tenants/{id}/invoice   → generate an invoice
GET  /api/v1/enterprise/tenants/{id}/fleet     → fleet health
POST /api/v1/enterprise/tenants/{id}/dsar/export|erase → compliance DSAR
GET  /api/v1/enterprise/sla | /health | /metrics
```

---

## 4. Database (`alembic upgrade head` → migration 016)

Nine additive tables: `tenants`, `organizations`, `enterprise_users`,
`memberships`, `api_keys` (hashes only), `audit_entries` (hash-chained),
`usage_records`, `invoices`, `fleet_nodes`. Existing product tables are untouched.

---

## 5. Folder structure (new package)

```
enterprise/
├── repository.py       tenant-scoped records + in-memory backend
├── tenancy/            context.py (isolation) · hierarchy.py (org tree)
├── rbac/               roles.py · enforcement.py (org-inherited checks)
├── audit/              hash-chained audit log
├── security/           API keys · IP allowlist · redaction
├── compliance/         retention · residency · consent · DSAR
├── gateway/            api_gateway.py (pipeline) · rate_limit.py (token bucket)
├── sla/                SLOs · latency · availability · error budgets
├── billing/            plans · metering · quotas · invoices
├── analytics/          per-tenant/org usage + hierarchy rollups
├── observability/      metrics · Prometheus · health · logs
├── fleet/              edge-node management + health
├── middleware.py       additive ASGI middleware (no handler changes)
├── service.py          EnterprisePlatform composition root
└── api/                deps.py · routes.py

backend/app/
├── models/models.py                        + 9 enterprise ORM models
├── alembic/versions/016_v31_enterprise.py
├── api/v1/__init__.py                       enterprise router registered
└── main.py                                  enterprise middleware wired (guarded)

tests/test_v31_enterprise.py                 18 tests
```

---

## 6. Guarantees, verified by tests (`test_v31_enterprise.py`)

- **Tenant isolation** — cross-tenant access denied (`test_tenant_data_isolation`).
- **Org hierarchy** — paths, subtree, ancestry (`test_org_hierarchy_paths_and_subtree`).
- **RBAC inheritance** — roles flow down the org tree, not up (`test_rbac_org_inheritance`).
- **Tamper-evident audit** — hash chain detects edits (`test_audit_hash_chain_detects_tampering`).
- **Security** — keys hashed + revocable; IP allowlist; redaction (`test_api_keys_*`, `test_ip_allowlist_and_redaction`).
- **Rate limiting** — token bucket enforces plan RPM (`test_rate_limit_token_bucket`).
- **SLA** — breach + error-budget burn (`test_sla_breach_and_error_budget`).
- **Billing** — quota + invoice overage (`test_billing_quota_and_invoice_overage`).
- **Analytics** — hierarchy rollup (`test_analytics_hierarchy_rollup`).
- **Observability** — metrics + Prometheus + health (`test_observability_metrics_and_health`).
- **Fleet** — heartbeat + auto-offline (`test_fleet_heartbeat_and_stale_offline`).
- **Compliance** — DSAR, residency, consent, retention (`test_compliance_*`).
- **Gateway** — provisioning + 401/403 (`test_provision_and_gateway_pipeline`, `test_suspended_tenant_blocked`).
- **Existing APIs unchanged** — passthrough without a key (`test_existing_apis_pass_through_unchanged`).
- **No regression** — V20–V31 = **192/192 passing**.

Run: `pytest tests/test_v31_enterprise.py -q`
