from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Classification, Message, OutboundDelivery, Ticket

PUBLIC_TICKET_FIELDS = (
    "public_id",
    "status",
    "category",
    "priority",
    "subject",
    "customer_email",
    "created_at",
    "escalation_reasons",
)


def latest_classification(session: Session, ticket_id: int) -> Classification | None:
    return session.scalar(
        select(Classification)
        .join(Message, Classification.message_id == Message.id)
        .where(Message.ticket_id == ticket_id)
        .order_by(Classification.id.desc())
        .limit(1)
    )


def reply_previews(session: Session, ticket_ids: list[int]) -> dict[int, str]:
    if not ticket_ids:
        return {}
    rows = session.execute(
        select(Message.ticket_id, Message.body)
        .where(Message.ticket_id.in_(ticket_ids), Message.direction == "out")
        .order_by(Message.id)
    ).all()
    previews: dict[int, str] = {}
    for ticket_id, body in rows:
        previews[ticket_id] = body
    return previews


def ticket_to_summary(ticket: Ticket, reply_preview: str | None = None) -> dict:
    return {
        "public_id": ticket.public_id,
        "channel": ticket.channel,
        "status": ticket.status,
        "category": ticket.category,
        "priority": ticket.priority,
        "subject": ticket.subject,
        "customer_email": ticket.customer_email,
        "created_at": ticket.created_at,
        "escalation_reasons": ticket.escalation_reasons or [],
        "reply_preview": reply_preview,
    }


def classification_to_dict(classification: Classification) -> dict:
    return {
        "category": classification.category,
        "intent": classification.intent,
        "confidence": classification.confidence,
        "urgency": classification.urgency,
        "sentiment": classification.sentiment,
        "needs_human": classification.needs_human,
        "reasons": classification.reasons or [],
        "order_id": classification.order_id,
        "language": classification.language,
        "model": classification.model,
        "latency_ms": classification.latency_ms,
        "created_at": classification.created_at,
    }


def ticket_to_detail(session: Session, ticket: Ticket) -> dict:
    messages = ticket.messages
    last_out = next(
        (message.body for message in reversed(messages) if message.direction == "out"),
        None,
    )
    classification = latest_classification(session, ticket.id)

    payload = ticket_to_summary(ticket, last_out)
    payload["customer_name"] = ticket.customer_name
    payload["messages"] = [
        {
            "id": message.id,
            "direction": message.direction,
            "author": message.author,
            "body": message.body,
            "created_at": message.created_at,
        }
        for message in messages
    ]
    payload["classification"] = classification_to_dict(classification) if classification else None
    return payload


def delivery_to_dict(delivery: OutboundDelivery) -> dict:
    return {
        "id": delivery.id,
        "ticket_public_id": delivery.ticket.public_id,
        "kind": delivery.kind,
        "transport": delivery.transport,
        "status": delivery.status,
        "attempts": delivery.attempts,
        "max_attempts": delivery.max_attempts,
        "next_attempt_at": delivery.next_attempt_at,
        "last_error": delivery.last_error,
        "response_status": delivery.response_status,
        "created_at": delivery.created_at,
        "delivered_at": delivery.delivered_at,
    }
