"""
enterprise/ — CropDoctor Enterprise Platform Layer (V31).

Turns the platform into enterprise software without touching the existing
product APIs. Everything here is additive: a request middleware wraps the app and
runs the enterprise pipeline (tenant resolution → authn → RBAC → rate limit →
metering → SLA timing → audit), and new admin endpoints expose control-plane
capabilities. Existing route handlers are unchanged.

Capabilities:
    tenancy/        multi-tenancy + organization hierarchy + data isolation
    rbac/           roles → permissions with wildcards + org-inherited checks
    audit/          append-only, hash-chained (tamper-evident) audit log
    security/       hashed API keys, IP allowlist, secret handling
    compliance/     retention, data residency, DSAR export/delete, consent
    gateway/        request pipeline + token-bucket rate limiting
    sla/            SLO targets, latency/availability, error budgets, breaches
    billing/        plans, metering, quotas, invoices
    analytics/      per-tenant/org usage aggregates
    observability/  metrics registry (Prometheus export), health, structured logs
    fleet/          device/edge-node management + health + org assignment
    middleware.py   ASGI middleware (no handler changes)
    service.py      EnterprisePlatform composition root

Pure logic over an injected repository (project convention): fully unit-testable
with zero infrastructure.
"""

__version__ = "31.0.0"
