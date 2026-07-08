"""
enterprise/gateway/api_gateway.py — the request pipeline.

A single ``handle`` that every request passes through BEFORE reaching the
unchanged product handlers:

    authenticate (API key) → resolve tenant/plan → check tenant status →
    IP allowlist → rate limit → meter usage → (hand off) → record SLA + audit

It returns a GatewayDecision the middleware acts on (200/401/403/429). All
cross-cutting enterprise concerns live here, so product code stays clean.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from enterprise.tenancy.context import TenantContext


@dataclass
class GatewayDecision:
    allowed: bool
    status: int = 200
    reason: str = "ok"
    context: Optional[TenantContext] = None
    headers: dict[str, str] = field(default_factory=dict)


class ApiGateway:
    def __init__(self, *, security, rate_limiter, billing=None, sla=None,
                 audit=None, observability=None) -> None:
        self.security = security
        self.rl = rate_limiter
        self.billing = billing
        self.sla = sla
        self.audit = audit
        self.obs = observability

    def handle(self, *, api_key: Optional[str], path: str, method: str = "GET",
               ip: str = "", allowlist: Optional[list[str]] = None,
               tenant_status: Optional[str] = None) -> GatewayDecision:
        if self.obs:
            self.obs.incr("gateway_requests_total")
        # 1. authenticate
        key = self.security.authenticate(api_key) if api_key else None
        if key is None:
            self._audit(None, "authn", path, "denied")
            if self.obs:
                self.obs.incr("gateway_auth_failures_total")
            return GatewayDecision(False, 401, "invalid or missing API key")
        tenant_id = key.tenant_id
        # 2. tenant status
        if tenant_status == "suspended":
            return GatewayDecision(False, 403, "tenant suspended")
        # 3. IP allowlist
        if not self.security.ip_allowed(ip, allowlist):
            self._audit(tenant_id, "ip_block", path, "denied")
            return GatewayDecision(False, 403, "ip not allowed")
        plan = getattr(key, "plan", None) or "starter"
        # 4. rate limit
        rr = self.rl.check(key.key_hash, plan)
        if not rr.allowed:
            if self.obs:
                self.obs.incr("gateway_rate_limited_total")
            return GatewayDecision(False, 429, "rate limit exceeded",
                                   headers={"Retry-After": str(rr.retry_after_s),
                                            "X-RateLimit-Limit": str(rr.limit_rpm)})
        # 5. meter usage (billing)
        if self.billing:
            self.billing.meter(tenant_id, "api_call")
        ctx = TenantContext(tenant_id=tenant_id, plan=plan, api_key_id=key.id)
        return GatewayDecision(True, 200, "ok", context=ctx,
                               headers={"X-RateLimit-Remaining": str(rr.remaining)})

    def observe_response(self, *, endpoint: str, tenant_id: Optional[str],
                         latency_ms: float, ok: bool) -> None:
        if self.sla:
            self.sla.record(endpoint, latency_ms, ok)
        if self.obs:
            self.obs.observe("http_request_ms", latency_ms)
            self.obs.incr("http_responses_total", labels={"ok": str(ok)})

    def _audit(self, tenant_id, action, resource, result):
        if self.audit and tenant_id:
            self.audit.record(tenant_id=tenant_id, actor="gateway",
                              action=action, resource=resource, result=result)
