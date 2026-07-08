"""
enterprise/analytics/analytics.py — usage analytics per tenant / org.

Aggregates metered usage into the numbers an enterprise buyer cares about: calls
and decisions over time, active orgs, and a rollup that respects the org
hierarchy (a parent's figure sums its whole subtree). Feeds admin dashboards.
"""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any, Optional

from enterprise.repository import InMemoryEnterpriseRepo
from enterprise.tenancy.hierarchy import OrgHierarchy


class Analytics:
    def __init__(self, repo: InMemoryEnterpriseRepo,
                 hierarchy: Optional[OrgHierarchy] = None) -> None:
        self.repo = repo
        self.h = hierarchy

    def tenant_summary(self, tenant_id: str, *, window_days: float = 30.0
                       ) -> dict[str, Any]:
        since = time.time() - window_days * 86400
        rows = self.repo.usage_for(tenant_id, since=since)
        by_metric: dict[str, float] = defaultdict(float)
        by_org: dict[str, float] = defaultdict(float)
        for u in rows:
            by_metric[u.metric] += u.quantity
            if u.org_id:
                by_org[u.org_id] += u.quantity
        return {"tenant_id": tenant_id, "window_days": window_days,
                "totals": dict(by_metric),
                "active_orgs": len(by_org),
                "by_org": dict(by_org)}

    def org_rollup(self, tenant_id: str, org_id: str, *, metric: str = "api_call",
                   window_days: float = 30.0) -> dict[str, Any]:
        """Usage for an org INCLUDING its whole subtree (hierarchy rollup)."""
        since = time.time() - window_days * 86400
        subtree = self.h.subtree_ids(org_id) if self.h else {org_id}
        total = sum(u.quantity for u in self.repo.usage_for(tenant_id, since=since)
                    if u.org_id in subtree and u.metric == metric)
        return {"org_id": org_id, "metric": metric, "subtree_orgs": len(subtree),
                "total": total}

    def timeseries(self, tenant_id: str, metric: str, *, buckets: int = 7,
                   window_days: float = 7.0) -> list[dict[str, Any]]:
        now = time.time()
        since = now - window_days * 86400
        width = (window_days * 86400) / buckets
        series = [0.0] * buckets
        for u in self.repo.usage_for(tenant_id, since=since):
            if u.metric != metric:
                continue
            b = min(buckets - 1, int((u.ts - since) / width))
            series[b] += u.quantity
        return [{"bucket": i, "value": series[i]} for i in range(buckets)]
