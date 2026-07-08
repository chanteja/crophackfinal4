"""
enterprise/billing/billing.py — plans, metering, quotas, invoices.

Usage-based billing on top of tenant plans. ``meter`` records each billable event
(usage-based); ``within_quota`` enforces monthly caps; ``generate_invoice`` prices
metered usage into line items. Plans define both a base fee and per-unit
overage — standard SaaS economics.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional

from enterprise.repository import Invoice, InMemoryEnterpriseRepo, UsageRecord

# plan → {base_inr, included (per metric), overage (₹ per unit), rate_rpm}
PLANS: dict[str, dict[str, Any]] = {
    "trial":      {"base": 0,      "included": {"api_call": 5000, "decision": 500},
                   "overage": {"api_call": 0.0, "decision": 0.0}},
    "starter":    {"base": 50000,  "included": {"api_call": 100000, "decision": 10000},
                   "overage": {"api_call": 0.05, "decision": 1.0}},
    "pro":        {"base": 200000, "included": {"api_call": 2000000, "decision": 200000},
                   "overage": {"api_call": 0.03, "decision": 0.6}},
    "enterprise": {"base": 500000, "included": {"api_call": 50000000, "decision": 5000000},
                   "overage": {"api_call": 0.01, "decision": 0.3}},
}


class Billing:
    def __init__(self, repo: InMemoryEnterpriseRepo) -> None:
        self.repo = repo

    def meter(self, tenant_id: str, metric: str, quantity: float = 1.0,
              org_id: Optional[str] = None) -> None:
        self.repo.add_usage(UsageRecord(tenant_id=tenant_id, metric=metric,
                                        quantity=quantity, org_id=org_id))

    def usage_totals(self, tenant_id: str, *, since: float = 0.0) -> dict[str, float]:
        totals: dict[str, float] = {}
        for u in self.repo.usage_for(tenant_id, since=since):
            totals[u.metric] = totals.get(u.metric, 0.0) + u.quantity
        return totals

    def within_quota(self, tenant_id: str, plan: str, metric: str, *,
                     since: float = 0.0) -> bool:
        included = PLANS.get(plan, PLANS["starter"])["included"].get(metric)
        if included is None:
            return True
        return self.usage_totals(tenant_id, since=since).get(metric, 0.0) < included

    def generate_invoice(self, tenant_id: str, plan: str, period: str, *,
                         since: float = 0.0) -> Invoice:
        p = PLANS.get(plan, PLANS["starter"])
        totals = self.usage_totals(tenant_id, since=since)
        items = [{"item": f"{plan} base", "qty": 1, "amount": p["base"]}]
        total = float(p["base"])
        for metric, used in totals.items():
            incl = p["included"].get(metric, 0)
            over = max(0.0, used - incl)
            rate = p["overage"].get(metric, 0.0)
            amount = round(over * rate, 2)
            items.append({"item": f"{metric} overage", "qty": over,
                          "unit": rate, "amount": amount})
            total += amount
        inv = Invoice(tenant_id=tenant_id, period=period, line_items=items,
                      total=round(total, 2))
        return self.repo.add_invoice(inv)
