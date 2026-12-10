from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import timedelta
from time import perf_counter

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import constants as c
from app.config import Settings
from app.core.classification import ClassificationResult, Classifier
from app.core.decision import Decision, decide
from app.core.normalize import build_context, normalize_body, summarize_subject
from app.core.renderer import MissingTemplateData, render
from app.metrics import metrics
from app.models import Classification, Message, ReplyTemplate, Ticket, utcnow
from app.schemas import InboundMessage
from app.services.delivery import DeliveryService
from app.services.serializers import latest_classification

logger = logging.getLogger(__name__)


@dataclass
class InboundResult:
    ticket: Ticket
    classification: Classification | None
    duplicate: bool = False


class SupportPipeline:
    """Normalize -> classify -> decide -> reply/escalate -> persist."""

    def __init__(
        self,
        session: Session,
        classifier: Classifier,
        settings: Settings,
        delivery: DeliveryService | None = None,
    ):
        self.session = session
        self.classifier = classifier
        self.settings = settings
        self.delivery = delivery

    async def handle_inbound(
        self, payload: InboundMessage, idempotency_key: str | None = None
    ) -> InboundResult:
        text = normalize_body(payload.body)
        email = (payload.customer_email or "").strip().lower() or None
        key = self._dedupe_key(payload, text, idempotency_key)

        existing = self.session.scalar(select(Ticket).where(Ticket.dedupe_key == key))
        if existing:
            return InboundResult(
                ticket=existing,
                classification=latest_classification(self.session, existing.id),
                duplicate=True,
            )

        previous_contacts = self._previous_contacts(email)

        ticket = Ticket(
            channel=payload.channel,
            external_id=payload.external_id,
            customer_email=email,
            customer_name=(payload.customer_name or "").strip() or None,
            subject=payload.subject or summarize_subject(text) or "No subject",
            status=c.STATUS_RECEIVED,
            category=c.OTHER,
            priority="normal",
            escalation_reasons=[],
            dedupe_key=key,
        )
        self.session.add(ticket)
        try:
            self.session.flush()
        except IntegrityError:
            # A concurrent request inserted the same message first.
            self.session.rollback()
            existing = self.session.scalar(select(Ticket).where(Ticket.dedupe_key == key))
            if existing is None:
                raise
            return InboundResult(
                ticket=existing,
                classification=latest_classification(self.session, existing.id),
                duplicate=True,
            )

        inbound = Message(
            ticket_id=ticket.id,
            direction="in",
            author="customer",
            body=text,
            external_id=payload.external_id if payload.channel == "email" else None,
            in_reply_to=payload.in_reply_to,
            references=" ".join(payload.references) or None,
            raw_payload=payload.model_dump(mode="json"),
        )
        self.session.add(inbound)
        self.session.flush()

        result, failure, latency_ms = await self._classify(text, payload)
        template = self.session.scalar(
            select(ReplyTemplate).where(ReplyTemplate.category == result.category)
        )
        decision = decide(
            text=text,
            classification=result,
            template=template,
            settings=self.settings,
            previous_contacts=previous_contacts,
        )

        reply_body: str | None = None
        if decision.auto_reply and template is not None:
            try:
                reply_body = render(
                    template.body_template,
                    build_context(ticket, result, self.settings),
                )
            except MissingTemplateData as exc:
                decision = Decision(
                    auto_reply=False,
                    reasons=decision.reasons + ("missing_template_data",),
                    priority=decision.priority,
                )
                logger.warning(
                    "Template missing data ticket=%s fields=%s",
                    ticket.public_id,
                    sorted(exc.missing),
                )

        ticket.category = result.category
        ticket.priority = decision.priority
        ticket.escalation_reasons = list(decision.reasons)

        if reply_body is not None:
            ticket.status = c.STATUS_AUTO_REPLIED
            self.session.add(
                Message(
                    ticket_id=ticket.id,
                    direction="out",
                    author="bot",
                    body=reply_body,
                )
            )
        else:
            ticket.status = c.STATUS_NEEDS_HUMAN

        self.session.add(
            Classification(
                message_id=inbound.id,
                category=result.category,
                intent=(result.intent or "")[:120],
                confidence=result.confidence,
                urgency=result.urgency,
                sentiment=result.sentiment,
                needs_human=not decision.auto_reply,
                reasons=list(decision.reasons),
                order_id=result.order_id,
                language=(result.language or "en")[:16],
                model=self.classifier.name,
                latency_ms=latency_ms,
                raw_json=(
                    {"error": failure, "provider": self.classifier.name}
                    if failure
                    else result.model_dump()
                ),
            )
        )

        if self.delivery is not None:
            if reply_body is not None:
                self.delivery.enqueue_customer_reply(
                    self.session, ticket, reply_body, kind="auto_reply"
                )
            elif ticket.status == c.STATUS_NEEDS_HUMAN:
                self.delivery.enqueue_escalation(self.session, ticket)

        self.session.commit()
        metrics.inc("support_tickets_ingested_total")
        if reply_body is not None:
            metrics.inc("support_auto_replies_total")
        else:
            metrics.inc("support_escalations_total")
        logger.info(
            "Ticket %s category=%s status=%s confidence=%.2f reasons=%s",
            ticket.public_id,
            ticket.category,
            ticket.status,
            result.confidence,
            decision.reasons,
        )

        if self.delivery is not None and self.settings.delivery_immediate_dispatch:
            try:
                await self.delivery.dispatch_due(limit=5)
            except Exception:
                # The outbox row is committed; the background worker will retry.
                logger.exception("Immediate delivery dispatch failed")

        return InboundResult(
            ticket=ticket,
            classification=latest_classification(self.session, ticket.id),
            duplicate=False,
        )

    async def _classify(
        self, text: str, payload: InboundMessage
    ) -> tuple[ClassificationResult, str | None, float]:
        start = perf_counter()
        try:
            result = await self.classifier.classify(
                text,
                context={"subject": payload.subject, "channel": payload.channel},
            )
            failure = None
        except Exception as exc:
            # Fail closed: an unreachable or confused model must never auto-reply.
            logger.exception("Classification failed; escalating")
            metrics.inc("support_classifier_errors_total")
            result = ClassificationResult(
                category=c.OTHER,
                confidence=0.0,
                needs_human=True,
                needs_human_reason="classifier_error",
            )
            failure = f"{type(exc).__name__}: {exc}"
        latency_ms = round((perf_counter() - start) * 1000, 2)
        return result, failure, latency_ms

    def _previous_contacts(self, email: str | None) -> int:
        if not email:
            return 0
        cutoff = utcnow() - timedelta(hours=self.settings.repeat_contact_window_hours)
        count = self.session.scalar(
            select(func.count(Ticket.id)).where(
                Ticket.customer_email == email,
                Ticket.created_at >= cutoff,
            )
        )
        return int(count or 0)

    @staticmethod
    def _dedupe_key(payload: InboundMessage, text: str, idempotency_key: str | None) -> str:
        if idempotency_key:
            seed = f"idempotency:{payload.channel}:{idempotency_key}"
        elif payload.external_id:
            seed = f"external:{payload.channel}:{payload.external_id}"
        else:
            seed = (
                f"content:{payload.channel}:"
                f"{(payload.customer_email or '').strip().lower()}:"
                f"{(payload.customer_name or '').strip().lower()}:{text}"
            )
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()
