"""
enterprise/rbac/enforcement.py — org-scoped, hierarchy-aware access checks.

A user's effective permissions on a target org = the union of the roles granted
on that org AND any ancestor org (a role at Region applies to every District
under it). ``check`` raises; ``allowed`` returns a bool. All checks are
tenant-isolated first.
"""

from __future__ import annotations

from typing import Optional

from enterprise.rbac.roles import has_any, permissions_for
from enterprise.repository import InMemoryEnterpriseRepo
from enterprise.tenancy.hierarchy import OrgHierarchy


class RBAC:
    def __init__(self, repo: InMemoryEnterpriseRepo, hierarchy: OrgHierarchy) -> None:
        self.repo = repo
        self.h = hierarchy

    def effective_permissions(self, user_id: str, org_id: str) -> set[str]:
        covering = self.h.ancestors_or_self(org_id)        # target + its ancestors
        perms: set[str] = set()
        for m in self.repo.user_memberships(user_id):
            if m.org_id in covering:
                perms |= permissions_for(m.role)
        return perms

    def roles_on(self, user_id: str, org_id: str) -> list[str]:
        covering = self.h.ancestors_or_self(org_id)
        return [m.role for m in self.repo.user_memberships(user_id)
                if m.org_id in covering]

    def allowed(self, user_id: str, org_id: str, permission: str) -> bool:
        return has_any(self.effective_permissions(user_id, org_id), permission)

    def check(self, user_id: str, org_id: str, permission: str) -> None:
        if not self.allowed(user_id, org_id, permission):
            raise PermissionError(f"denied: {permission} on org {org_id}")
