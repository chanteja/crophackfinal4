"""
enterprise/rbac/roles.py — roles → permissions (with wildcards).

Permissions are ``resource:action`` strings; roles grant sets of them, and ``*``
/ ``resource:*`` wildcards keep the matrix small. This is the policy; enforcement
(org-scoped, hierarchy-aware) lives in ``enforcement.py``.
"""

from __future__ import annotations

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "owner":    {"*"},
    "admin":    {"tenant:read", "user:manage", "org:manage", "fleet:manage",
                 "billing:read", "audit:read", "decision:*", "analytics:read",
                 "compliance:manage"},
    "operator": {"decision:read", "decision:write", "fleet:read",
                 "analytics:read", "network:read"},
    "analyst":  {"analytics:read", "decision:read", "audit:read"},
    "viewer":   {"decision:read", "analytics:read"},
    "billing":  {"billing:read", "billing:manage"},
}


def permissions_for(role: str) -> set[str]:
    return ROLE_PERMISSIONS.get(role, set())


def permission_match(granted: str, requested: str) -> bool:
    if granted == "*" or granted == requested:
        return True
    if granted.endswith(":*"):
        return requested.split(":", 1)[0] == granted[:-2]
    return False


def has_any(granted: set[str], requested: str) -> bool:
    return any(permission_match(g, requested) for g in granted)
