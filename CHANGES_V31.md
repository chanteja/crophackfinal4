# CHANGES V31 — Enterprise Platform

Transforms the platform into enterprise software — multi-tenancy, RBAC, audit,
fleet, org hierarchy, API gateway, rate limiting, SLA, billing, analytics,
security, compliance, observability — WITHOUT changing existing APIs. Everything
is applied by an additive request middleware + a new admin control plane. See
`ENTERPRISE.md`.

## New package `enterprise/`
- **tenancy/** — multi-tenancy (`TenantContext` isolation) + organization
  hierarchy (materialized paths, subtree queries).
- **rbac/** — roles→permissions with wildcards + org-inherited enforcement.
- **audit/** — append-only, hash-chained, tamper-evident audit log.
- **security/** — hashed API keys, constant-time auth, revoke, IP allowlist,
  secret redaction.
- **compliance/** — retention, data residency, consent, DSAR export/erase.
- **gateway/** — request pipeline + per-tenant token-bucket rate limiting.
- **sla/** — SLOs, latency percentiles, availability, error budgets, breaches.
- **billing/** — plans, metering, quotas, invoices with overage.
- **analytics/** — per-tenant/org usage + hierarchy rollups + timeseries.
- **observability/** — metrics registry, Prometheus export, health, JSON logs.
- **fleet/** — edge-node registration/heartbeat/health + org assignment.
- **middleware.py** — additive ASGI middleware (existing handlers unchanged).
- **service.py** — `EnterprisePlatform` composition root + provisioning.

## Non-breaking integration
`main.py` adds the enterprise middleware in a guarded `try/except`. Requests
without an `X-API-Key` to existing endpoints pass through untouched; telephony/
webhooks are exempt; only opt-in requests and `/api/v1/enterprise` are enforced.

## Database (`alembic upgrade head` → migration 016)
Nine additive tables: tenants, organizations, enterprise_users, memberships,
api_keys, audit_entries, usage_records, invoices, fleet_nodes.

## APIs (additive) — `/api/v1/enterprise`
provision tenants, orgs, keys; audit, analytics, usage, invoice; fleet +
heartbeat; DSAR export/erase; sla, health, metrics.

## Tests
`tests/test_v31_enterprise.py` — 18 tests across all thirteen capabilities plus
the headline "existing APIs pass through unchanged". Full suite: **192/192 passing**.
