"""
enterprise/tenancy/hierarchy.py — the organization hierarchy.

Organizations form a tree per tenant (e.g. Company → Region → District → Team),
stored with a parent id and a materialized path for O(1) subtree queries. The
hierarchy is what makes RBAC and analytics roll up: a role or a metric at a
parent org applies to / aggregates its whole subtree.
"""

from __future__ import annotations

from typing import Optional

from enterprise.repository import InMemoryEnterpriseRepo, Organization


class OrgHierarchy:
    def __init__(self, repo: InMemoryEnterpriseRepo) -> None:
        self.repo = repo

    def create(self, tenant_id: str, name: str, *, parent_id: Optional[str] = None,
               kind: str = "org") -> Organization:
        parent = self.repo.orgs.get(parent_id) if parent_id else None
        if parent_id and parent is None:
            raise ValueError("unknown parent org")
        if parent and parent.tenant_id != tenant_id:
            raise ValueError("parent belongs to a different tenant")
        path = (parent.path if parent else "") + "/" + name
        return self.repo.add_org(Organization(tenant_id=tenant_id, name=name,
                                              parent_id=parent_id, kind=kind, path=path))

    def ancestors(self, org_id: str) -> list[Organization]:
        out, cur = [], self.repo.orgs.get(org_id)
        while cur and cur.parent_id:
            cur = self.repo.orgs.get(cur.parent_id)
            if cur:
                out.append(cur)
        return out

    def ancestors_or_self(self, org_id: str) -> set[str]:
        ids = {org_id}
        for o in self.ancestors(org_id):
            ids.add(o.id)
        return ids

    def descendants(self, org_id: str) -> list[Organization]:
        org = self.repo.orgs.get(org_id)
        if not org:
            return []
        return [o for o in self.repo.tenant_orgs(org.tenant_id)
                if o.id != org_id and o.path.startswith(org.path + "/")]

    def is_ancestor(self, ancestor_id: str, node_id: str) -> bool:
        a = self.repo.orgs.get(ancestor_id)
        n = self.repo.orgs.get(node_id)
        return bool(a and n and (n.path == a.path or n.path.startswith(a.path + "/")))

    def subtree_ids(self, org_id: str) -> set[str]:
        return {org_id} | {o.id for o in self.descendants(org_id)}
