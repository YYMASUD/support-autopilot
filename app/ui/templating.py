from __future__ import annotations

import logging
from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app import __version__
from app import constants as c
from app.core.security import constant_time_equals, new_csrf_token

logger = logging.getLogger(__name__)

UI_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = UI_DIR / "templates"
STATIC_DIR = UI_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATE_DIR))

STATUS_LABELS = {
    c.STATUS_RECEIVED: "Received",
    c.STATUS_AUTO_REPLIED: "Auto-replied",
    c.STATUS_NEEDS_HUMAN: "Needs human",
    c.STATUS_OPEN: "Open",
    c.STATUS_CLOSED: "Closed",
}

STATUS_CLASSES = {
    c.STATUS_RECEIVED: "badge-neutral",
    c.STATUS_AUTO_REPLIED: "badge-success",
    c.STATUS_NEEDS_HUMAN: "badge-danger",
    c.STATUS_OPEN: "badge-info",
    c.STATUS_CLOSED: "badge-muted",
}

PRIORITY_CLASSES = {
    "high": "badge-danger",
    "normal": "badge-neutral",
    "low": "badge-muted",
}


def _format_datetime(value) -> str:
    if not value:
        return "—"
    return value.strftime("%Y-%m-%d %H:%M")


def _format_short_datetime(value) -> str:
    if not value:
        return "—"
    return value.strftime("%d %b %H:%M")


def _category_label(value: str) -> str:
    return c.CATEGORY_LABELS.get(value, value or "—")


templates.env.filters["datetime"] = _format_datetime
templates.env.filters["shortdatetime"] = _format_short_datetime
templates.env.filters["category_label"] = _category_label
templates.env.filters["status_label"] = lambda value: STATUS_LABELS.get(value, value)


def ensure_csrf(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = new_csrf_token()
        request.session["csrf"] = token
    return token


def verify_csrf(request: Request, token: str) -> None:
    expected = request.session.get("csrf")
    if not expected or not token or not constant_time_equals(expected, token):
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="invalid CSRF token")


def flash(request: Request, message: str, level: str = "success") -> None:
    existing = list(request.session.get("flash", []))
    existing.append({"message": message, "level": level})
    request.session["flash"] = existing


def render(
    request: Request,
    name: str,
    *,
    current_user=None,
    status_code: int = 200,
    **context,
):
    csrf_token = ensure_csrf(request)
    flashes = list(request.session.pop("flash", []) or [])
    context.update(
        request=request,
        current_user=current_user,
        csrf_token=csrf_token,
        flashes=flashes,
        version=__version__,
        nav_path=request.url.path,
        STATUS_LABELS=STATUS_LABELS,
        STATUS_CLASSES=STATUS_CLASSES,
        PRIORITY_CLASSES=PRIORITY_CLASSES,
        TICKET_STATUSES=c.TICKET_STATUSES,
        CATEGORIES=c.CATEGORIES,
        CATEGORY_LABELS=c.CATEGORY_LABELS,
        PRIORITIES=c.PRIORITIES,
    )
    return templates.TemplateResponse(request, name, context, status_code=status_code)
