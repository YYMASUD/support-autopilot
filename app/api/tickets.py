from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import constants as c
from app.api.deps import get_session, require_admin
from app.models import Message, Ticket
from app.schemas import AgentReply, TicketDetail, TicketList, TicketPatch
from app.services.corrections import record_correction
from app.services.csat import prepare_survey
from app.services.serializers import reply_previews, ticket_to_detail, ticket_to_summary

router = APIRouter(prefix="/tickets", tags=["tickets"], dependencies=[Depends(require_admin)])


def _get_ticket(session: Session, public_id: str) -> Ticket:
    ticket = session.scalar(select(Ticket).where(Ticket.public_id == public_id))
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="ticket not found")
    return ticket


@router.get("", response_model=TicketList)
def list_tickets(
    status_filter: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_session),
) -> TicketList:
    if status_filter is not None and status_filter not in c.TICKET_STATUSES:
        raise HTTPException(status_code=422, detail=f"unknown status: {status_filter}")
    if category is not None and category not in c.CATEGORIES:
        raise HTTPException(status_code=422, detail=f"unknown category: {category}")

    filters = []
    if status_filter:
        filters.append(Ticket.status == status_filter)
    if category:
        filters.append(Ticket.category == category)

    total = session.scalar(select(func.count()).select_from(Ticket).where(*filters)) or 0
    tickets = session.scalars(
        select(Ticket)
        .where(*filters)
        .order_by(Ticket.created_at.desc(), Ticket.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    previews = reply_previews(session, [ticket.id for ticket in tickets])

    return TicketList(
        items=[ticket_to_summary(ticket, previews.get(ticket.id)) for ticket in tickets],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{public_id}", response_model=TicketDetail)
def get_ticket(public_id: str, session: Session = Depends(get_session)) -> TicketDetail:
    ticket = _get_ticket(session, public_id)
    return TicketDetail(**ticket_to_detail(session, ticket))


@router.post("/{public_id}/reply", response_model=TicketDetail)
async def agent_reply(
    public_id: str,
    payload: AgentReply,
    request: Request,
    session: Session = Depends(get_session),
) -> TicketDetail:
    ticket = _get_ticket(session, public_id)
    body = payload.body.strip()
    if not body:
        raise HTTPException(status_code=422, detail="reply body cannot be empty")

    session.add(Message(ticket_id=ticket.id, direction="out", author="agent", body=body))
    ticket.status = c.STATUS_OPEN
    delivery = request.app.state.delivery
    if delivery is not None:
        delivery.enqueue_customer_reply(session, ticket, body, kind="agent_reply", author="agent")
    session.commit()

    if delivery is not None and request.app.state.settings.delivery_immediate_dispatch:
        await delivery.dispatch_due(limit=5)

    return TicketDetail(**ticket_to_detail(session, ticket))


@router.patch("/{public_id}", response_model=TicketDetail)
def update_ticket(
    public_id: str,
    payload: TicketPatch,
    request: Request,
    session: Session = Depends(get_session),
) -> TicketDetail:
    ticket = _get_ticket(session, public_id)
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    category = updates.get("category")
    if category and category != ticket.category:
        record_correction(session, ticket, category, corrected_by="api")
    for field, value in updates.items():
        setattr(ticket, field, value)
    if ticket.status == c.STATUS_CLOSED:
        prepare_survey(
            session,
            ticket,
            request.app.state.settings,
            request.app.state.delivery,
        )
    session.commit()
    return TicketDetail(**ticket_to_detail(session, ticket))
