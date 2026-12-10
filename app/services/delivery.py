from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import constants as c
from app.config import Settings
from app.metrics import metrics
from app.models import Message, OutboundDelivery, Ticket, utcnow

logger = logging.getLogger(__name__)


class DeliveryService:
    """Durable outbox for reply and escalation webhooks.

    Deliveries are written in the same transaction as the ticket, then attempted
    asynchronously. Failed attempts are retried with exponential backoff and end
    in `dead_letter` after `delivery_max_attempts`.
    """

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker,
        client: httpx.AsyncClient | None = None,
        email_sender=None,
    ):
        self.settings = settings
        self.session_factory = session_factory
        self.email_sender = email_sender
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=settings.notification_timeout_seconds)

    @property
    def email_available(self) -> bool:
        return bool(
            self.email_sender is not None
            and getattr(self.email_sender, "available", True)
            and self.settings.email_address
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    # --- payloads -------------------------------------------------------------
    @staticmethod
    def reply_payload(ticket: Ticket, body: str) -> dict:
        return {
            "type": "auto_reply",
            "ticket_id": ticket.public_id,
            "channel": ticket.channel,
            "to": {"email": ticket.customer_email, "name": ticket.customer_name},
            "subject": ticket.subject,
            "body": body,
            "category": ticket.category,
            "created_at": ticket.created_at.isoformat(),
        }

    @staticmethod
    def escalation_payload(ticket: Ticket) -> dict:
        return {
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
        }

    @staticmethod
    def agent_reply_payload(ticket: Ticket, body: str, author: str) -> dict:
        return {
            "type": "agent_reply",
            "ticket_id": ticket.public_id,
            "channel": ticket.channel,
            "to": {"email": ticket.customer_email, "name": ticket.customer_name},
            "subject": ticket.subject,
            "body": body,
            "author": author,
            "category": ticket.category,
            "created_at": utcnow().isoformat(),
        }

    # --- enqueue --------------------------------------------------------------
    def enqueue_reply(self, session: Session, ticket: Ticket, body: str) -> OutboundDelivery | None:
        return self._enqueue(
            session,
            ticket,
            kind="reply",
            url=self.settings.outbound_webhook_url,
            payload=self.reply_payload(ticket, body),
        )

    def enqueue_escalation(self, session: Session, ticket: Ticket) -> OutboundDelivery | None:
        return self._enqueue(
            session,
            ticket,
            kind="escalation",
            url=self.settings.escalation_webhook_url,
            payload=self.escalation_payload(ticket),
        )

    def enqueue_agent_reply(
        self, session: Session, ticket: Ticket, body: str, author: str
    ) -> OutboundDelivery | None:
        return self._enqueue(
            session,
            ticket,
            kind="agent_reply",
            url=self.settings.outbound_webhook_url,
            payload=self.agent_reply_payload(ticket, body, author),
        )

    def enqueue_customer_reply(
        self,
        session: Session,
        ticket: Ticket,
        body: str,
        *,
        kind: str,
        author: str = "Support",
    ) -> OutboundDelivery | None:
        """Route a customer-facing reply to SMTP for email tickets, else webhook."""

        if ticket.channel == "email" and self.email_available:
            return self._enqueue_email(session, ticket, body, kind=kind, author=author)
        if kind == "agent_reply":
            return self.enqueue_agent_reply(session, ticket, body, author)
        return self.enqueue_reply(session, ticket, body)

    def _enqueue_email(
        self,
        session: Session,
        ticket: Ticket,
        body: str,
        *,
        kind: str,
        author: str,
    ) -> OutboundDelivery | None:
        if not ticket.customer_email:
            return None

        last_inbound = session.scalar(
            select(Message)
            .where(Message.ticket_id == ticket.id, Message.direction == "in")
            .order_by(Message.id.desc())
            .limit(1)
        )
        in_reply_to = last_inbound.external_id if last_inbound else None
        references = last_inbound.references if last_inbound else None

        delivery = OutboundDelivery(
            ticket_id=ticket.id,
            kind=kind,
            transport=c.DELIVERY_TRANSPORT_SMTP,
            url="smtp",
            payload={
                "type": "agent_reply" if kind == "agent_reply" else "auto_reply",
                "ticket_id": ticket.public_id,
                "to": ticket.customer_email,
                "subject": ticket.subject,
                "body": body,
                "author": author,
                "in_reply_to": in_reply_to,
                "references": references,
            },
            status=c.DELIVERY_PENDING,
            attempts=0,
            max_attempts=self.settings.delivery_max_attempts,
            next_attempt_at=utcnow(),
        )
        session.add(delivery)
        return delivery

    def _enqueue(
        self,
        session: Session,
        ticket: Ticket,
        kind: str,
        url: str | None,
        payload: dict,
    ) -> OutboundDelivery | None:
        if not url:
            return None
        delivery = OutboundDelivery(
            ticket_id=ticket.id,
            kind=kind,
            url=url,
            payload=payload,
            status=c.DELIVERY_PENDING,
            attempts=0,
            max_attempts=self.settings.delivery_max_attempts,
            next_attempt_at=utcnow(),
        )
        session.add(delivery)
        return delivery

    # --- dispatch -------------------------------------------------------------
    async def dispatch_due(self, limit: int = 20) -> int:
        """Attempt every pending delivery whose retry time has arrived."""

        with self.session_factory() as session:
            statement = (
                select(OutboundDelivery)
                .where(
                    OutboundDelivery.status == c.DELIVERY_PENDING,
                    OutboundDelivery.next_attempt_at <= utcnow(),
                )
                .order_by(OutboundDelivery.id)
                .limit(limit)
            )
            if session.get_bind().dialect.name != "sqlite":
                statement = statement.with_for_update(skip_locked=True)

            deliveries = list(session.scalars(statement))
            for delivery in deliveries:
                await self._attempt(delivery)
            session.commit()
            return len(deliveries)

    async def _attempt(self, delivery: OutboundDelivery) -> bool:
        delivery.attempts += 1
        delivery.response_status = None

        try:
            if delivery.transport == c.DELIVERY_TRANSPORT_SMTP:
                if self.email_sender is None:
                    raise RuntimeError("SMTP sender is not configured")
                code = await asyncio.to_thread(self.email_sender.send, delivery.payload)
                delivery.response_status = code
            else:
                await self._send_webhook(delivery)
        except Exception as exc:
            delivery.last_error = _error_label(exc, delivery.response_status)
            if delivery.attempts >= delivery.max_attempts:
                delivery.status = c.DELIVERY_DEAD_LETTER
                metrics.inc("support_delivery_attempts_total", result="dead_letter")
                logger.error(
                    "Delivery %s ticket=%s moved to dead letter after %s attempts",
                    delivery.id,
                    delivery.payload.get("ticket_id"),
                    delivery.attempts,
                )
            else:
                delay = min(
                    3600.0,
                    self.settings.delivery_base_backoff_seconds * (2 ** (delivery.attempts - 1)),
                )
                delivery.next_attempt_at = utcnow() + timedelta(seconds=delay)
                metrics.inc("support_delivery_attempts_total", result="retry")
                logger.warning(
                    "Delivery %s ticket=%s failed (%s); retrying in %.0fs",
                    delivery.id,
                    delivery.payload.get("ticket_id"),
                    delivery.last_error,
                    delay,
                )
            return False

        delivery.status = c.DELIVERY_DELIVERED
        delivery.delivered_at = utcnow()
        delivery.last_error = None
        metrics.inc("support_delivery_attempts_total", result="delivered")
        logger.info(
            "Delivery %s ticket=%s delivered",
            delivery.id,
            delivery.payload.get("ticket_id"),
        )
        return True

    async def _send_webhook(self, delivery: OutboundDelivery) -> None:
        body = json.dumps(delivery.payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-Support-Delivery-Id": str(delivery.id),
        }
        if self.settings.outbound_webhook_secret:
            secret = self.settings.outbound_webhook_secret.encode("utf-8")
            headers["X-Support-Secret"] = self.settings.outbound_webhook_secret
            headers["X-Support-Signature"] = (
                "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
            )

        response = await self._client.post(delivery.url, content=body, headers=headers)
        delivery.response_status = response.status_code
        response.raise_for_status()


def _error_label(exc: Exception, status_code: int | None) -> str:
    # Never store exception text or URLs: they may contain webhook secrets.
    label = type(exc).__name__
    if status_code is not None:
        label += f" (HTTP {status_code})"
    return label


async def delivery_worker(service: DeliveryService, poll_seconds: float) -> None:
    """Small in-process retry loop. Safe to run alongside request handling."""

    while True:
        try:
            await service.dispatch_due()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Delivery worker iteration failed")
        await asyncio.sleep(poll_seconds)
