"""
backend/app/core/events.py — CropDoctor V15 Event Bus

NEW FILE — V15

Redis Streams-based event bus for real-time synchronization across:
  - Callbot IVR (publishes all session lifecycle events)
  - Telegram Bot (subscribes + cross-posts IVR results to active chats)
  - Dashboard (subscribes via WebSocket gateway)

Design:
  - Uses Redis XADD/XREAD with consumer groups
  - Canonical CropDoctorEvent schema — all services use this
  - MAXLEN=100_000 keeps ~24h of events at peak load
  - Consumer groups: "dashboard", "telegram", "analytics"
"""

import json, logging, time, uuid
from dataclasses import dataclass, asdict
from typing import Optional

logger = logging.getLogger("cropdoctor.events")

STREAM_KEY = "crop.events"
STREAM_MAXLEN = 100_000

# ── Canonical event types ──────────────────────────────────────────────────
SESSION_STARTED    = "SESSION_STARTED"
LANG_SELECTED      = "LANG_SELECTED"
INTENT_CONFIRMED   = "INTENT_CONFIRMED"
SLOT_COLLECTED     = "SLOT_COLLECTED"
RESULT_DELIVERED   = "RESULT_DELIVERED"
SMS_SENT           = "SMS_SENT"
CALL_ENDED         = "CALL_ENDED"
IMAGE_RECEIVED     = "IMAGE_RECEIVED"
DISEASE_DETECTED   = "DISEASE_DETECTED"
ESCALATED_TO_AGENT = "ESCALATED_TO_AGENT"
TG_MESSAGE         = "TG_MESSAGE"
ERROR_OCCURRED     = "ERROR_OCCURRED"


@dataclass
class CropDoctorEvent:
    event_type: str
    channel:    str        # "ivr" | "telegram" | "whatsapp"
    session_id: str        # call_sid or telegram chat_id
    farmer_id:  str        # phone number E.164
    lang:       str        # "te" | "hi" | "en" | ...
    intent:     str        # "water_calc" | "crop_diag" | ...
    payload:    dict
    event_id:   str = ""
    ts_ms:      int = 0
    version:    str = "1"

    def __post_init__(self):
        if not self.event_id:
            self.event_id = str(uuid.uuid4())
        if not self.ts_ms:
            self.ts_ms = int(time.time() * 1000)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, data: str) -> "CropDoctorEvent":
        d = json.loads(data)
        return cls(**d)


async def publish_event(redis_client, event: CropDoctorEvent) -> bool:
    """Publish event to Redis stream. Non-blocking — failures are logged, not raised."""
    try:
        await redis_client.xadd(
            STREAM_KEY,
            {"data": event.to_json()},
            maxlen=STREAM_MAXLEN,
            approximate=True,
        )
        logger.debug(f"Event published: {event.event_type} session={event.session_id}")
        return True
    except Exception as exc:
        logger.warning(f"Event publish failed: {exc} (event={event.event_type})")
        return False


async def ensure_consumer_groups(redis_client):
    """Create consumer groups if they don't exist. Safe to call repeatedly."""
    for group in ("dashboard", "telegram", "analytics"):
        try:
            await redis_client.xgroup_create(STREAM_KEY, group, id="0", mkstream=True)
            logger.info(f"Consumer group '{group}' created")
        except Exception:
            pass  # Group already exists — normal


async def read_events(redis_client, group: str, consumer: str,
                      count: int = 10, block_ms: int = 500):
    """Read next batch of events for a consumer group."""
    try:
        msgs = await redis_client.xreadgroup(
            groupname=group, consumername=consumer,
            streams={STREAM_KEY: ">"},
            count=count, block=block_ms,
        )
        events = []
        for _, entries in (msgs or []):
            for entry_id, data in entries:
                try:
                    event = CropDoctorEvent.from_json(data["data"])
                    events.append((entry_id, event))
                except Exception as exc:
                    logger.warning(f"Failed to parse event: {exc}")
        return events
    except Exception as exc:
        logger.warning(f"xreadgroup failed: {exc}")
        return []


async def ack_event(redis_client, group: str, entry_id: str):
    """Acknowledge event processing."""
    try:
        await redis_client.xack(STREAM_KEY, group, entry_id)
    except Exception as exc:
        logger.warning(f"xack failed: {exc}")


def make_event(event_type: str, channel: str, session_id: str,
               farmer_id: str, lang: str, intent: str = "", payload: dict = None) -> CropDoctorEvent:
    """Convenience factory for creating events."""
    return CropDoctorEvent(
        event_type=event_type, channel=channel, session_id=session_id,
        farmer_id=farmer_id, lang=lang, intent=intent, payload=payload or {},
    )
