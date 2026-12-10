from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import constants as c
from app.config import Settings
from app.core.classification import Classifier
from app.email.parser import InboundEmail
from app.models import Message, Ticket, utcnow
from app.schemas import InboundMessage
from app.services.delivery import DeliveryService
from app.services.pipeline import SupportPipeline

logger = logging.getLogger(__name__)


@dataclass
class EmailIngestResult:
    ticket: Ticket
    duplicate: bool = False
    threaded: bool = False


class EmailIngestor:
    """Maps an email onto a new ticket or an existing conversation thread."""

    def __init__(
        self,
        session: Session,
        classifier: Classifier,
        settings: Settings,
        delivery: DeliveryService | None = None,
        order_lookup=None,
    ):
        self.session = session
        self.classifier = classifier
        self.settings = settings
        self.delivery = delivery
        self.order_lookup = order_lookup

    async def ingest(self, email: InboundEmail) -> EmailIngestResult:
        existing = self.session.scalar(
            select(Message).where(Message.external_id == email.message_id)
        )
        if existing is not None:
            return EmailIngestResult(ticket=existing.ticket, duplicate=True, threaded=False)

        thread_ticket = self._find_thread_ticket(email)
        if thread_ticket is not None:
            return self._append_thread_reply(thread_ticket, email)

        pipeline = SupportPipeline(
            session=self.session,
            classifier=self.classifier,
            settings=self.settings,
            delivery=self.delivery,
            order_lookup=self.order_lookup,
        )
        payload = InboundMessage(
            channel="email",
            external_id=email.message_id,
            customer_email=email.sender_email,
            customer_name=email.sender_name,
            subject=email.subject,
            body=email.body,
            in_reply_to=email.in_reply_to,
            references=email.references,
            metadata={
                "source": "imap",
                "attachments": email.attachments,
            },
        )
        result = await pipeline.handle_inbound(payload, idempotency_key=email.message_id)
        return EmailIngestResult(ticket=result.ticket, duplicate=result.duplicate, threaded=False)

    def _find_thread_ticket(self, email: InboundEmail) -> Ticket | None:
        candidates = [value for value in [email.in_reply_to, *email.references] if value]
        if not candidates:
            return None
        return self.session.scalar(
            select(Ticket)
            .join(Message, Message.ticket_id == Ticket.id)
            .where(Message.external_id.in_(candidates))
            .order_by(Message.id.desc())
            .limit(1)
        )

    def _append_thread_reply(self, ticket: Ticket, email: InboundEmail) -> EmailIngestResult:
        message = Message(
            ticket_id=ticket.id,
            direction="in",
            author="customer",
            body=email.body,
            external_id=email.message_id,
            in_reply_to=email.in_reply_to,
            references=" ".join(email.references) or None,
            raw_payload={
                "source": "imap",
                "attachments": email.attachments,
                "subject": email.subject,
            },
        )
        self.session.add(message)

        reasons = list(ticket.escalation_reasons or [])
        if "thread_reply" not in reasons:
            reasons.append("thread_reply")
        ticket.escalation_reasons = reasons
        ticket.status = c.STATUS_NEEDS_HUMAN
        ticket.updated_at = utcnow()

        if self.delivery is not None:
            self.delivery.enqueue_escalation(self.session, ticket)

        self.session.commit()
        logger.info("Email thread reply ticket=%s message=%s", ticket.public_id, email.message_id)
        return EmailIngestResult(ticket=ticket, duplicate=False, threaded=True)
