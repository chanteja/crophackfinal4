"""
app/services/notification_service.py — Generic notification abstraction layer.

Provides a channel-agnostic interface for sending farmer alerts and messages.
Currently backed by Telegram (primary). Future channels can be added by
implementing the NotificationChannel protocol without touching call-sites.

Design:
  - NotificationChannel: protocol (interface) any channel must satisfy
  - TelegramChannel: wraps telegram_service for programmatic sends
  - NotificationService: routes to the correct channel per farmer record
"""

import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class NotificationChannel(Protocol):
    """Abstract interface every messaging backend must satisfy."""

    async def send(self, recipient_id: str, message: str) -> bool:
        """Send a plain-text message. Returns True on success."""
        ...


class TelegramChannel:
    """Telegram-backed notification channel."""

    async def send(self, recipient_id: str, message: str) -> bool:
        try:
            from backend.app.services.telegram_service import telegram_service
            await telegram_service.send_text(recipient_id, message)
            return True
        except Exception as exc:
            logger.warning(f"TelegramChannel.send failed for {recipient_id}: {exc}")
            return False


class NotificationService:
    """
    Routes notifications to the appropriate channel based on the farmer record.

    Resolution order:
      1. Telegram (if farmer.telegram_id is set)
      2. Extendable: add SMS, push, email channels here in future
    """

    def __init__(self):
        self._telegram = TelegramChannel()

    async def send_alert(self, farmer, message: str) -> bool:
        """
        Send an alert to a farmer using their registered channel.

        Args:
            farmer: ORM Farmer instance (must have telegram_id attribute).
            message: Plain-text / Markdown message body.

        Returns:
            True if message was dispatched successfully, False otherwise.
        """
        if getattr(farmer, "telegram_id", None):
            return await self._telegram.send(farmer.telegram_id, message)

        logger.debug(
            f"No notification channel available for farmer {getattr(farmer, 'id', '?')}"
        )
        return False


# Singleton — import and use directly
notification_service = NotificationService()
