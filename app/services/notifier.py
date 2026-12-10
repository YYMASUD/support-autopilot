from __future__ import annotations

import logging

import httpx

from app.config import Settings
from app.models import Ticket

logger = logging.getLogger(__name__)


class Notifier:
    """Best-effort outbound webhooks for delivered replies and escalations.

    Delivery happens after the ticket is committed, so a broken integration can
    never lose an inbound message. Failures are logged, not raised.
    """

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=settings.notification_timeout_seconds)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def send_reply(self, ticket: Ticket, body: str) -> bool:
        if not self.settings.outbound_webhook_url:
            return False
        return await self._post(
            label="outbound_reply",
            url=self.settings.outbound_webhook_url,
            payload={
                "type": "auto_reply",
                "ticket_id": ticket.public_id,
                "channel": ticket.channel,
                "to": {
                    "email": ticket.customer_email,
                    "name": ticket.customer_name,
                },
                "subject": ticket.subject,
                "body": body,
                "category": ticket.category,
                "created_at": ticket.created_at.isoformat(),
            },
        )

    async def notify_escalation(self, ticket: Ticket) -> bool:
        if not self.settings.escalation_webhook_url:
            return False
        return await self._post(
            label="escalation",
            url=self.settings.escalation_webhook_url,
            payload={
                "type": "escalation",
                "ticket_id": ticket.public_id,
                "channel": ticket.channel,
                "priority": ticket.priority,
                "category": ticket.category,
                "reasons": list(ticket.escalation_reasons or []),
                "subject": ticket.subject,
                "customer_email": ticket.customer_email,
                "customer_name": ticket.customer_name,
                "created_at": ticket.created_at.isoformat(),
            },
        )

    async def _post(self, label: str, url: str, payload: dict) -> bool:
        headers = {"Content-Type": "application/json"}
        if self.settings.outbound_webhook_secret:
            headers["X-Support-Secret"] = self.settings.outbound_webhook_secret

        try:
            response = await self._client.post(url, json=payload, headers=headers)
            response.raise_for_status()
        except Exception as exc:
            # Deliberately avoid logging the exception text: a URL may contain a secret.
            logger.warning(
                "Could not deliver %s webhook ticket=%s error=%s",
                label,
                payload.get("ticket_id"),
                type(exc).__name__,
            )
            return False

        logger.info("Delivered %s webhook ticket=%s", label, payload.get("ticket_id"))
        return True
