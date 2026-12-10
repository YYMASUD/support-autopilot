from __future__ import annotations

import math
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import constants as c
from app.api.deps import get_session
from app.models import (
    ClassificationCorrection,
    CsatResponse,
    Message,
    OutboundDelivery,
    ReplyTemplate,
    Ticket,
    User,
    utcnow,
)
from app.services.corrections import record_correction
from app.services.csat import prepare_survey, survey_url
from app.services.reporting import build_stats
from app.services.serializers import (
    delivery_to_dict,
    reply_previews,
    ticket_to_detail,
    ticket_to_summary,
)
from app.services.users import UserError, authenticate, create_user
from app.ui.templating import ensure_csrf, flash, render, verify_csrf

router = APIRouter(prefix="/ui", tags=["ui"])

PAGE_SIZE = 25


def get_current_user(request: Request, session: Session = Depends(get_session)) -> User:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=303,
            headers={"Location": f"/ui/login?next={quote(request.url.path)}"},
        )
    user = session.get(User, user_id)
    if user is None or not user.active:
        request.session.clear()
        raise HTTPException(status_code=303, headers={"Location": "/ui/login"})
    return user


def _safe_next(value: str | None) -> str:
    if value and value.startswith("/ui") and not value.startswith("//"):
        return value
    return "/ui"


def _users_exist(session: Session) -> bool:
    return bool(session.scalar(select(func.count(User.id))))


@router.get("/login")
def login_page(request: Request, session: Session = Depends(get_session)):
    if request.session.get("user_id"):
        return RedirectResponse("/ui", status_code=303)
    return render(
        request,
        "login.html",
        next=_safe_next(request.query_params.get("next")),
        users_exist=_users_exist(session),
    )


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(default=""),
    password: str = Form(default=""),
    csrf_token: str = Form(default=""),
    next: str = Form(default="/ui"),
    session: Session = Depends(get_session),
):
    host = request.client.host if request.client else "unknown"
    if not request.app.state.login_limiter.allow(host):
        return render(
            request,
            "login.html",
            error="Too many login attempts. Try again in a minute.",
            email=email,
            next=_safe_next(next),
            users_exist=_users_exist(session),
            status_code=429,
        )

    try:
        verify_csrf(request, csrf_token)
    except HTTPException:
        return render(
            request,
            "login.html",
            error="Your session expired. Please try again.",
            email=email,
            next=_safe_next(next),
            users_exist=_users_exist(session),
            status_code=403,
        )

    user = authenticate(session, email, password)
    if user is None:
        return render(
            request,
            "login.html",
            error="Invalid email or password.",
            email=email,
            next=_safe_next(next),
            users_exist=_users_exist(session),
            status_code=401,
        )

    request.session.clear()
    request.session["user_id"] = user.id
    ensure_csrf(request)
    flash(request, f"Welcome back, {user.name}.")
    return RedirectResponse(_safe_next(next), status_code=303)


@router.post("/logout")
def logout(
    request: Request,
    csrf_token: str = Form(default=""),
):
    verify_csrf(request, csrf_token)
    request.session.clear()
    return RedirectResponse("/ui/login", status_code=303)


@router.get("")
def dashboard(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    stats = build_stats(session)
    recent = list(session.scalars(select(Ticket).order_by(Ticket.created_at.desc()).limit(8)).all())
    previews = reply_previews(session, [ticket.id for ticket in recent])
    delivery_counts = stats["deliveries"]
    dead_letters = delivery_counts.get(c.DELIVERY_DEAD_LETTER, 0)
    pending = delivery_counts.get(c.DELIVERY_PENDING, 0)

    return render(
        request,
        "dashboard.html",
        current_user=user,
        stats=stats,
        recent=[ticket_to_summary(ticket, previews.get(ticket.id)) for ticket in recent],
        dead_letters=dead_letters,
        pending_deliveries=pending,
    )


@router.get("/tickets")
def ticket_list(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    status_filter: str | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
):
    filters = []
    if status_filter in c.TICKET_STATUSES:
        filters.append(Ticket.status == status_filter)
    if category in c.CATEGORIES:
        filters.append(Ticket.category == category)
    if priority in c.PRIORITIES:
        filters.append(Ticket.priority == priority)
    if q:
        like = f"%{q.strip()}%"
        filters.append(
            or_(
                Ticket.subject.ilike(like),
                Ticket.customer_email.ilike(like),
                Ticket.public_id.ilike(like),
                Ticket.messages.any(Message.body.ilike(like)),
            )
        )

    total = session.scalar(select(func.count()).select_from(Ticket).where(*filters)) or 0
    pages = max(1, math.ceil(total / PAGE_SIZE))
    page = min(page, pages)
    tickets = list(
        session.scalars(
            select(Ticket)
            .where(*filters)
            .order_by(Ticket.created_at.desc(), Ticket.id.desc())
            .limit(PAGE_SIZE)
            .offset((page - 1) * PAGE_SIZE)
        ).all()
    )
    previews = reply_previews(session, [ticket.id for ticket in tickets])

    return render(
        request,
        "tickets.html",
        current_user=user,
        tickets=[ticket_to_summary(ticket, previews.get(ticket.id)) for ticket in tickets],
        total=total,
        page=page,
        pages=pages,
        filters={
            "status": status_filter or "",
            "category": category or "",
            "priority": priority or "",
            "q": q or "",
        },
    )


@router.get("/tickets/{public_id}")
def ticket_detail(
    public_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    ticket = session.scalar(select(Ticket).where(Ticket.public_id == public_id))
    if ticket is None:
        return render(
            request,
            "error.html",
            current_user=user,
            title="Ticket not found",
            message="That ticket does not exist or was deleted.",
            status_code=404,
        )

    deliveries = list(
        session.scalars(
            select(OutboundDelivery)
            .where(OutboundDelivery.ticket_id == ticket.id)
            .order_by(OutboundDelivery.id.desc())
        ).all()
    )
    survey = session.scalar(select(CsatResponse).where(CsatResponse.ticket_id == ticket.id))
    corrections = list(
        session.scalars(
            select(ClassificationCorrection)
            .where(ClassificationCorrection.ticket_id == ticket.id)
            .order_by(ClassificationCorrection.id.desc())
            .limit(10)
        ).all()
    )
    return render(
        request,
        "ticket_detail.html",
        current_user=user,
        ticket=ticket_to_detail(session, ticket),
        deliveries=[delivery_to_dict(delivery) for delivery in deliveries],
        survey=survey,
        survey_link=survey_url(request.app.state.settings, survey.token) if survey else None,
        corrections=corrections,
    )


@router.post("/tickets/{public_id}/reply")
async def ticket_reply(
    public_id: str,
    request: Request,
    body: str = Form(default=""),
    close_after: str | None = Form(default=None),
    csrf_token: str = Form(default=""),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    verify_csrf(request, csrf_token)
    ticket = session.scalar(select(Ticket).where(Ticket.public_id == public_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="ticket not found")

    text = body.strip()
    if not text:
        flash(request, "Reply cannot be empty.", "error")
        return RedirectResponse(f"/ui/tickets/{public_id}", status_code=303)

    session.add(Message(ticket_id=ticket.id, direction="out", author="agent", body=text))
    ticket.status = c.STATUS_CLOSED if close_after else c.STATUS_OPEN
    ticket.updated_at = utcnow()
    delivery = request.app.state.delivery
    if delivery is not None:
        delivery.enqueue_customer_reply(session, ticket, text, kind="agent_reply", author=user.name)
    if ticket.status == c.STATUS_CLOSED:
        prepare_survey(session, ticket, request.app.state.settings, delivery)
    session.commit()

    if delivery is not None and request.app.state.settings.delivery_immediate_dispatch:
        await delivery.dispatch_due(limit=5)

    flash(request, "Reply sent." if not close_after else "Reply sent and ticket closed.")
    return RedirectResponse(f"/ui/tickets/{public_id}", status_code=303)


@router.post("/tickets/{public_id}/status")
def ticket_status(
    public_id: str,
    request: Request,
    status: str = Form(default=""),
    category: str = Form(default=""),
    priority: str = Form(default=""),
    note: str = Form(default="", max_length=1000),
    corrected_auto_reply: str = Form(default=""),
    csrf_token: str = Form(default=""),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    verify_csrf(request, csrf_token)
    ticket = session.scalar(select(Ticket).where(Ticket.public_id == public_id))
    if ticket is None:
        raise HTTPException(status_code=404, detail="ticket not found")

    if category in c.CATEGORIES and category != ticket.category:
        label = (
            True
            if corrected_auto_reply == "yes"
            else False
            if corrected_auto_reply == "no"
            else None
        )
        record_correction(
            session,
            ticket,
            category,
            corrected_by=user.name,
            note=note,
            corrected_auto_reply=label,
        )

    if status in c.TICKET_STATUSES:
        ticket.status = status
    if category in c.CATEGORIES:
        ticket.category = category
    if priority in c.PRIORITIES:
        ticket.priority = priority
    ticket.updated_at = utcnow()
    if ticket.status == c.STATUS_CLOSED:
        prepare_survey(
            session,
            ticket,
            request.app.state.settings,
            request.app.state.delivery,
        )
    session.commit()
    flash(request, "Ticket updated.")
    return RedirectResponse(f"/ui/tickets/{public_id}", status_code=303)


@router.get("/replies")
def reply_templates(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    templates = list(session.scalars(select(ReplyTemplate).order_by(ReplyTemplate.category)).all())
    return render(
        request,
        "replies.html",
        current_user=user,
        templates=templates,
    )


@router.post("/replies/{category}")
def reply_template_update(
    category: str,
    request: Request,
    body_template: str = Form(default=""),
    auto_send: str | None = Form(default=None),
    active: str | None = Form(default=None),
    csrf_token: str = Form(default=""),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    verify_csrf(request, csrf_token)
    if category not in c.CATEGORIES:
        raise HTTPException(status_code=404, detail="unknown category")
    if not body_template.strip():
        flash(request, "Template body cannot be empty.", "error")
        return RedirectResponse("/ui/replies", status_code=303)

    template = session.scalar(select(ReplyTemplate).where(ReplyTemplate.category == category))
    if template is None:
        template = ReplyTemplate(category=category)
        session.add(template)
    template.body_template = body_template
    template.auto_send = auto_send is not None
    template.active = active is not None
    session.commit()
    flash(request, f"Template for {c.CATEGORY_LABELS[category]} saved.")
    return RedirectResponse("/ui/replies", status_code=303)


@router.get("/settings")
def settings_page(
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    users = list(session.scalars(select(User).order_by(User.created_at)).all())
    settings = request.app.state.settings
    return render(
        request,
        "settings.html",
        current_user=user,
        settings=settings,
        users=users,
        stats=build_stats(session),
        db_label="SQLite" if settings.is_sqlite else settings.database_url.split(":")[0],
    )


@router.post("/settings/users")
def settings_create_user(
    request: Request,
    name: str = Form(default=""),
    email: str = Form(default=""),
    password: str = Form(default=""),
    role: str = Form(default="agent"),
    csrf_token: str = Form(default=""),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    verify_csrf(request, csrf_token)
    if user.role != "owner":
        raise HTTPException(status_code=403, detail="owner role required")
    try:
        create_user(
            session,
            email=email,
            name=name,
            password=password,
            role=role,
        )
    except UserError as exc:
        flash(request, str(exc), "error")
    else:
        flash(request, f"User {email.strip().lower()} created.")
    return RedirectResponse("/ui/settings", status_code=303)
