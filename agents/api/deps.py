"""agents/api/deps.py — process-singleton MultiAgentSystem provider."""
from __future__ import annotations

import logging
from agents.service import MultiAgentSystem

logger = logging.getLogger("agents.api.deps")
_MAS: MultiAgentSystem | None = None


def get_mas() -> MultiAgentSystem:
    global _MAS
    if _MAS is None:
        _MAS = MultiAgentSystem()
        logger.info("MultiAgentSystem initialised (%d agents)",
                    len(_MAS.registry.all()))
    return _MAS


async def persist_decision(farm_id: str, rec) -> None:
    try:
        import uuid as uuidlib
        from backend.app.core.database import AsyncSessionLocal
        from backend.app.models.models import AgentDecisionRow
        async with AsyncSessionLocal() as db:
            db.add(AgentDecisionRow(
                id=uuidlib.uuid4(), farm_id=farm_id,
                primary_action=rec.primary_action, confidence=rec.confidence,
                decisions=rec.decisions, advisories=rec.advisories,
                dissent=rec.dissent, contributors=rec.contributors,
                explanation=rec.explanation))
            await db.commit()
    except Exception as exc:  # pragma: no cover
        logger.warning("agent decision persist skipped: %s", exc)
