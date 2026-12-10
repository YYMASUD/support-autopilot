from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import constants as c
from app.api.deps import get_session, require_admin
from app.models import Classification, OutboundDelivery, Ticket, utcnow

router = APIRouter(tags=["stats"], dependencies=[Depends(require_admin)])


@router.get("/stats")
def stats(session: Session = Depends(get_session)) -> dict:
    total = session.scalar(select(func.count()).select_from(Ticket)) or 0
    by_status = dict(
        session.execute(select(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status)).all()
    )
    by_category = dict(
        session.execute(
            select(Ticket.category, func.count(Ticket.id)).group_by(Ticket.category)
        ).all()
    )
    since = utcnow() - timedelta(hours=24)
    last_24h = (
        session.scalar(select(func.count()).select_from(Ticket).where(Ticket.created_at >= since))
        or 0
    )
    avg_confidence = session.scalar(select(func.avg(Classification.confidence)))
    avg_latency = session.scalar(select(func.avg(Classification.latency_ms)))
    deliveries_by_status = dict(
        session.execute(
            select(OutboundDelivery.status, func.count(OutboundDelivery.id)).group_by(
                OutboundDelivery.status
            )
        ).all()
    )

    auto_replied = by_status.get(c.STATUS_AUTO_REPLIED, 0)
    needs_human = by_status.get(c.STATUS_NEEDS_HUMAN, 0)

    return {
        "total_tickets": total,
        "last_24h": last_24h,
        "by_status": by_status,
        "by_category": by_category,
        "auto_replied": auto_replied,
        "needs_human": needs_human,
        "auto_reply_rate": round(auto_replied / total, 3) if total else 0.0,
        "escalation_rate": round(needs_human / total, 3) if total else 0.0,
        "avg_confidence": round(float(avg_confidence or 0), 3),
        "avg_classification_ms": round(float(avg_latency or 0), 2),
        "deliveries": deliveries_by_status,
    }
