from __future__ import annotations

import html
import re

from app.models import Ticket

_TAG_RE = re.compile(r"<[^>]{1,200}>")
_LINE_WS_RE = re.compile(r"[ \t\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def normalize_body(raw: str) -> str:
    """Strip HTML email noise and collapse whitespace without destroying paragraphs."""

    text = html.unescape(raw or "")
    text = _TAG_RE.sub(" ", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [_LINE_WS_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def summarize_subject(body: str, limit: int = 80) -> str:
    first_line = body.strip().splitlines()[0] if body.strip() else ""
    if len(first_line) <= limit:
        return first_line
    return first_line[: limit - 3].rstrip() + "..."


def build_context(ticket: Ticket, classification, settings) -> dict[str, str]:
    """Values available to reply templates. Empty values are treated as missing."""

    return {
        "customer_name": (ticket.customer_name or "").strip() or "there",
        "order_id": (classification.order_id or "").strip() if classification else "",
        "business_name": settings.business_name,
        "business_hours": settings.business_hours,
        "support_email": settings.support_email,
        "category": classification.category if classification else "",
        "subject": (ticket.subject or "").strip(),
    }
