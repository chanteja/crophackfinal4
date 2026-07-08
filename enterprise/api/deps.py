"""enterprise/api/deps.py — process-singleton EnterprisePlatform."""
from __future__ import annotations

from enterprise.service import EnterprisePlatform

_PLATFORM: EnterprisePlatform | None = None


def get_platform() -> EnterprisePlatform:
    global _PLATFORM
    if _PLATFORM is None:
        _PLATFORM = EnterprisePlatform()
    return _PLATFORM
