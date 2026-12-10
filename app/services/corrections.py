from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import constants as c
from app.models import ClassificationCorrection, Message, Ticket
from app.services.serializers import latest_classification


def record_correction(
    session: Session,
    ticket: Ticket,
    corrected_category: str,
    *,
    corrected_by: str,
    note: str | None = None,
    corrected_auto_reply: bool | None = None,
) -> ClassificationCorrection | None:
    if corrected_category not in c.CATEGORIES:
        return None
    if corrected_category == ticket.category:
        return None

    latest = latest_classification(session, ticket.id)
    correction = ClassificationCorrection(
        ticket_id=ticket.id,
        classification_id=latest.id if latest else None,
        original_category=ticket.category,
        corrected_category=corrected_category,
        corrected_auto_reply=corrected_auto_reply,
        note=(note or "").strip() or None,
        corrected_by=(corrected_by or "agent")[:200],
    )
    session.add(correction)
    return correction


def list_corrections(session: Session, limit: int = 200) -> list[ClassificationCorrection]:
    return list(
        session.scalars(
            select(ClassificationCorrection)
            .order_by(
                ClassificationCorrection.created_at.desc(),
                ClassificationCorrection.id.desc(),
            )
            .limit(limit)
        ).all()
    )


def export_correction_cases(session: Session) -> list[dict]:
    """Latest correction per ticket, shaped like the golden evaluation dataset."""

    corrections = list(
        session.scalars(
            select(ClassificationCorrection).order_by(
                ClassificationCorrection.created_at.desc(),
                ClassificationCorrection.id.desc(),
            )
        ).all()
    )
    seen: set[int] = set()
    cases: list[dict] = []

    for correction in corrections:
        if correction.ticket_id in seen:
            continue
        seen.add(correction.ticket_id)

        text = session.scalar(
            select(Message.body)
            .where(
                Message.ticket_id == correction.ticket_id,
                Message.direction == "in",
            )
            .order_by(Message.id)
            .limit(1)
        )
        if not text:
            continue

        case = {
            "text": text,
            "expected_category": correction.corrected_category,
            "source_ticket": correction.ticket.public_id,
        }
        if correction.corrected_auto_reply is not None:
            case["expected_auto_reply"] = correction.corrected_auto_reply
        cases.append(case)

    return cases


def correction_stats(session: Session) -> dict:
    total = session.scalar(select(func.count(ClassificationCorrection.id))) or 0
    by_category = dict(
        session.execute(
            select(
                ClassificationCorrection.corrected_category,
                func.count(ClassificationCorrection.id),
            ).group_by(ClassificationCorrection.corrected_category)
        ).all()
    )
    auto_labeled = (
        session.scalar(
            select(func.count(ClassificationCorrection.id)).where(
                ClassificationCorrection.corrected_auto_reply.is_not(None)
            )
        )
        or 0
    )
    return {
        "total": total,
        "by_category": by_category,
        "auto_labeled": auto_labeled,
    }
