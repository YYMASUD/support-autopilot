from __future__ import annotations

import secrets

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import constants as c
from app.config import Settings
from app.models import CsatResponse, Ticket, utcnow
from app.services.delivery import DeliveryService


def survey_url(settings: Settings, token: str) -> str | None:
    if not settings.public_base_url:
        return None
    return f"{settings.public_base_url.rstrip('/')}/csat/{token}"


def get_survey(session: Session, token: str) -> CsatResponse | None:
    return session.scalar(select(CsatResponse).where(CsatResponse.token == token))


def prepare_survey(
    session: Session,
    ticket: Ticket,
    settings: Settings,
    delivery: DeliveryService | None = None,
) -> CsatResponse | None:
    if ticket.status != c.STATUS_CLOSED:
        return None

    survey = session.scalar(select(CsatResponse).where(CsatResponse.ticket_id == ticket.id))
    if survey is not None:
        return survey

    survey = CsatResponse(
        ticket_id=ticket.id,
        token=secrets.token_urlsafe(24),
    )
    session.add(survey)
    session.flush()

    url = survey_url(settings, survey.token)
    if url and delivery is not None:
        queued = delivery.enqueue_csat(session, ticket, url)
        if queued is not None:
            survey.sent_at = utcnow()
    return survey


def record_response(session: Session, token: str, score: int, comment: str) -> CsatResponse | None:
    survey = get_survey(session, token)
    if survey is None:
        return None
    if survey.submitted_at is not None:
        return survey

    survey.score = score
    survey.comment = (comment or "").strip() or None
    survey.submitted_at = utcnow()
    session.commit()
    return survey


def csat_stats(session: Session) -> dict:
    sent = session.scalar(select(func.count(CsatResponse.id))) or 0
    responses = (
        session.scalar(
            select(func.count(CsatResponse.id)).where(CsatResponse.submitted_at.is_not(None))
        )
        or 0
    )
    average = session.scalar(select(func.avg(CsatResponse.score)))
    return {
        "sent": sent,
        "responses": responses,
        "response_rate": round(responses / sent, 3) if sent else 0.0,
        "avg_score": round(float(average), 2) if average is not None else 0.0,
    }
