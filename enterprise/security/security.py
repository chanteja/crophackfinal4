"""
enterprise/security/security.py — API keys, IP allowlist, secret hygiene.

API keys are shown once and stored only as salted hashes (never in plaintext);
verification is constant-time. Per-tenant IP allowlists and secret redaction
round out the request-level security controls the gateway enforces.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from typing import Optional

from enterprise.repository import ApiKey, InMemoryEnterpriseRepo

_SALT = os.getenv("ENTERPRISE_KEY_SALT", "cropdoctor-enterprise-v31")


def hash_key(raw: str) -> str:
    return hashlib.sha256(f"{_SALT}:{raw}".encode()).hexdigest()


class Security:
    def __init__(self, repo: InMemoryEnterpriseRepo) -> None:
        self.repo = repo

    # ── API keys ──────────────────────────────────────────────────────────
    def issue_key(self, tenant_id: str, *, label: str = "", plan: str = "starter",
                  scopes: Optional[list[str]] = None) -> tuple[str, ApiKey]:
        raw = "cd_" + secrets.token_urlsafe(24)          # shown ONCE
        key = ApiKey(tenant_id=tenant_id, key_hash=hash_key(raw), label=label,
                     plan=plan, scopes=scopes or [])
        self.repo.add_api_key(key)
        return raw, key                                  # caller must not persist raw

    def authenticate(self, raw_key: str) -> Optional[ApiKey]:
        key = self.repo.get_api_key(hash_key(raw_key))
        if key is None or not key.active:
            return None
        # constant-time confirm (defence-in-depth against timing)
        if not hmac.compare_digest(key.key_hash, hash_key(raw_key)):
            return None
        return key

    def revoke_key(self, key_hash: str) -> bool:
        k = self.repo.get_api_key(key_hash)
        if k:
            k.active = False
            return True
        return False

    # ── IP allowlist + secret hygiene ─────────────────────────────────────
    @staticmethod
    def ip_allowed(ip: str, allowlist: Optional[list[str]]) -> bool:
        if not allowlist:
            return True                                  # no restriction configured
        return ip in allowlist

    @staticmethod
    def redact(text: str) -> str:
        import re
        return re.sub(r"cd_[A-Za-z0-9_\-]{10,}", "cd_***REDACTED***", text)
