"""
enterprise/middleware.py — additive request middleware (no handler changes).

Wraps the existing FastAPI app. It ALWAYS observes (latency, metrics, SLA) and,
for requests that opt into the enterprise plane — an ``X-API-Key`` is present OR
the path is under an enforced prefix — it also enforces authn, tenant status, IP
allowlist and rate limits. Requests to existing public/webhook endpoints WITHOUT
a key pass straight through unchanged, so no current API is altered or broken.

``process()`` is the pure, unit-testable decision core; ``EnterpriseMiddleware``
is the thin ASGI adapter.
"""

from __future__ import annotations

import time
from typing import Any, Optional

DEFAULT_ENFORCED_PREFIXES = ("/api/v1/enterprise",)
EXEMPT_PREFIXES = ("/health", "/metrics", "/docs", "/openapi", "/redoc",
                   "/api/v1/ivr", "/api/v1/webhooks", "/api/v1/b2b")   # webhooks/telephony/b2b stay open


def process(platform, *, path: str, method: str, api_key: Optional[str], ip: str,
            enforced_prefixes=DEFAULT_ENFORCED_PREFIXES) -> dict[str, Any]:
    """Return {enforce, allowed, status, reason, headers, tenant_id}."""
    exempt = any(path.startswith(p) for p in EXEMPT_PREFIXES)
    opt_in = bool(api_key) or any(path.startswith(p) for p in enforced_prefixes)
    if exempt or not opt_in:
        return {"enforce": False, "allowed": True, "status": 200,
                "reason": "passthrough", "headers": {}, "tenant_id": None}
    decision = platform.gateway_check(api_key=api_key, path=path, method=method, ip=ip)
    return {"enforce": True, "allowed": decision.allowed, "status": decision.status,
            "reason": decision.reason, "headers": decision.headers,
            "tenant_id": decision.context.tenant_id if decision.context else None}


def build_middleware(platform, enforced_prefixes=DEFAULT_ENFORCED_PREFIXES):
    """Return a Starlette BaseHTTPMiddleware class bound to ``platform``."""
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    class EnterpriseMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            api_key = request.headers.get("x-api-key")
            ip = request.client.host if request.client else ""
            path = request.url.path
            d = process(platform, path=path, method=request.method,
                        api_key=api_key, ip=ip, enforced_prefixes=enforced_prefixes)
            if d["enforce"] and not d["allowed"]:
                return JSONResponse({"error": d["reason"]}, status_code=d["status"],
                                    headers=d["headers"])
            if d["tenant_id"]:
                request.state.tenant_id = d["tenant_id"]
            t0 = time.perf_counter()
            response = await call_next(request)
            latency = (time.perf_counter() - t0) * 1000.0
            platform.observe(endpoint=path, tenant_id=d.get("tenant_id"),
                             latency_ms=latency, ok=response.status_code < 500)
            for k, v in d["headers"].items():
                response.headers[k] = v
            return response

    return EnterpriseMiddleware
