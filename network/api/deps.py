"""network/api/deps.py — process-singleton NetworkIntelligence + best-effort persistence."""
from __future__ import annotations

import logging
import uuid as uuidlib

from network.service import NetworkIntelligence

logger = logging.getLogger("network.api.deps")
_NET: NetworkIntelligence | None = None


def get_network() -> NetworkIntelligence:
    global _NET
    if _NET is None:
        _NET = NetworkIntelligence()
    return _NET


async def persist_contribution(cell: str, crop: str, signal: str,
                               value, payload: dict, ts: float) -> None:
    """Persist the ALREADY-ANONYMIZED contribution (no identity is available)."""
    try:
        from backend.app.core.database import AsyncSessionLocal
        from backend.app.models.models import NetworkContributionRow
        from network.privacy import anon_token   # token re-derivation not needed here
        async with AsyncSessionLocal() as db:
            db.add(NetworkContributionRow(
                id=uuidlib.uuid4(), token=payload.pop("_token", None), cell=cell,
                crop=crop, signal_type=signal, value=value, payload=payload, ts=ts))
            await db.commit()
    except Exception as exc:  # pragma: no cover
        logger.warning("network persist skipped: %s", exc)
