"""
twin/bus.py — streaming event bus for the digital twin.

The twin is *event-driven*: producers (weather poller, satellite ingester,
sensor gateway, IVR/Telegram farmer actions) publish TwinEvents; the twin is a
consumer that folds each event into state. We keep the domain decoupled behind a
tiny ``EventBus`` protocol:

  • ``InMemoryBus``    synchronous fan-out — deterministic, used in tests and as
                       the single-node fast path.
  • ``RedisStreamBus`` Redis Streams (XADD / XREADGROUP) on a dedicated
                       ``twin.events`` stream with consumer groups — the
                       production streaming backbone, at-least-once with acks.

Both satisfy the same ``publish`` contract, so the synchroniser never knows
which one it's running on.
"""

from __future__ import annotations

import logging
from typing import Callable, Protocol

from twin.events import TwinEvent

logger = logging.getLogger("twin.bus")

TWIN_STREAM = "twin.events"
TWIN_STREAM_MAXLEN = 200_000
Handler = Callable[[TwinEvent], None]


class EventBus(Protocol):
    def publish(self, event: TwinEvent) -> None: ...
    def subscribe(self, handler: Handler) -> None: ...


class InMemoryBus:
    """Synchronous in-process pub/sub. Deterministic; no external deps."""

    def __init__(self) -> None:
        self._handlers: list[Handler] = []
        self.published: list[TwinEvent] = []

    def subscribe(self, handler: Handler) -> None:
        self._handlers.append(handler)

    def publish(self, event: TwinEvent) -> None:
        self.published.append(event)
        for h in self._handlers:
            try:
                h(event)
            except Exception as exc:                       # a bad handler must not
                logger.warning("twin handler failed: %s", exc)  # stall the stream


class RedisStreamBus:
    """Production adapter over Redis Streams. Async publish/consume with acks."""

    def __init__(self, redis_client, *, group: str = "twin",
                 consumer: str = "twin-1") -> None:
        self.redis = redis_client
        self.group = group
        self.consumer = consumer

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(TWIN_STREAM, self.group, id="0",
                                           mkstream=True)
        except Exception:
            pass  # already exists

    async def publish_async(self, event: TwinEvent) -> bool:
        import json
        try:
            await self.redis.xadd(TWIN_STREAM, {"data": json.dumps(event.to_dict())},
                                  maxlen=TWIN_STREAM_MAXLEN, approximate=True)
            return True
        except Exception as exc:
            logger.warning("twin publish failed: %s", exc)
            return False

    async def consume(self, handler: Handler, *, count: int = 50,
                      block_ms: int = 1000) -> int:
        """Read one batch, apply handler, ack. Returns number processed."""
        import json
        n = 0
        try:
            msgs = await self.redis.xreadgroup(
                groupname=self.group, consumername=self.consumer,
                streams={TWIN_STREAM: ">"}, count=count, block=block_ms)
            for _, entries in (msgs or []):
                for entry_id, data in entries:
                    try:
                        handler(TwinEvent.from_dict(json.loads(data["data"])))
                        await self.redis.xack(TWIN_STREAM, self.group, entry_id)
                        n += 1
                    except Exception as exc:
                        logger.warning("twin consume failed: %s", exc)
        except Exception as exc:
            logger.warning("xreadgroup failed: %s", exc)
        return n
