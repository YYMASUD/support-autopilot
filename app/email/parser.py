from __future__ import annotations

import re
from dataclasses import dataclass, field
from email import message_from_bytes
from email.header import decode_header, make_header
from email.message import Message as EmailMessage
from email.utils import parseaddr
from uuid import uuid4

from app.config import Settings
from app.core.normalize import normalize_body

_QUOTE_MARKERS = (
    re.compile(r"^On .+ wrote:\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"^_{10,}\s*$", re.MULTILINE),
)

_IGNORED_SUBJECT_PREFIXES = (
    "out of office",
    "automatic reply",
    "auto-reply",
    "autoreply",
    "auto response",
    "delivery status notification",
    "undeliverable",
)


@dataclass(frozen=True)
class InboundEmail:
    message_id: str
    sender_email: str
    sender_name: str
    subject: str
    body: str
    in_reply_to: str | None = None
    references: list[str] = field(default_factory=list)
    attachments: list[str] = field(default_factory=list)


def _decode_header(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def strip_quoted_reply(text: str) -> str:
    cleaned = text
    for marker in _QUOTE_MARKERS:
        match = marker.search(cleaned)
        if match:
            cleaned = cleaned[: match.start()]

    lines = [line for line in cleaned.splitlines() if not line.lstrip().startswith(">")]
    return "\n".join(lines).strip()


def is_ignored(message: EmailMessage, settings: Settings) -> bool:
    sender = parseaddr(_decode_header(message.get("From")))[1].strip().lower()
    own_addresses = {
        (value or "").strip().lower()
        for value in (
            settings.email_address,
            settings.imap_username,
            settings.smtp_username,
        )
        if value
    }
    if sender and sender in own_addresses:
        return True

    auto_submitted = (message.get("Auto-Submitted") or "").strip().lower()
    if auto_submitted and auto_submitted != "no":
        return True

    precedence = (message.get("Precedence") or "").strip().lower()
    if precedence in {"bulk", "junk", "list"}:
        return True

    if message.get("X-Autoreply") or message.get("X-Autorespond"):
        return True

    if message.get("List-Id") or message.get("List-Unsubscribe"):
        return True

    subject = _decode_header(message.get("Subject")).strip().lower()
    return bool(any(subject.startswith(prefix) for prefix in _IGNORED_SUBJECT_PREFIXES))


def _extract_body(message: EmailMessage) -> str:
    plain: str | None = None
    html: str | None = None

    for part in message.walk():
        if part.is_multipart():
            continue
        disposition = (part.get("Content-Disposition") or "").lower()
        if "attachment" in disposition:
            continue

        content_type = part.get_content_type()
        if content_type not in {"text/plain", "text/html"}:
            continue

        payload = part.get_payload(decode=True) or b""
        charset = part.get_content_charset() or "utf-8"
        try:
            decoded = payload.decode(charset, errors="replace")
        except LookupError:
            decoded = payload.decode("utf-8", errors="replace")

        if content_type == "text/plain" and plain is None:
            plain = decoded
        elif content_type == "text/html" and html is None:
            html = decoded

    if plain and plain.strip():
        body = plain
    elif html:
        body = normalize_body(html)
    else:
        body = (plain or "").strip()

    return strip_quoted_reply(body)


def parse_email(raw: bytes, settings: Settings) -> InboundEmail | None:
    message = message_from_bytes(raw)
    if is_ignored(message, settings):
        return None

    sender_name, sender_email = parseaddr(_decode_header(message.get("From")))
    sender_email = sender_email.strip().lower()
    if not sender_email or "@" not in sender_email:
        return None

    message_id = (message.get("Message-ID") or "").strip()
    if not message_id:
        message_id = f"<generated-{uuid4()}@support-autopilot.local>"

    body = _extract_body(message).strip()
    if not body:
        body = "(empty message)"

    references = (message.get("References") or "").split()
    attachments = [part.get_filename() for part in message.walk() if part.get_filename()]

    return InboundEmail(
        message_id=message_id,
        in_reply_to=(message.get("In-Reply-To") or "").strip() or None,
        references=references,
        sender_email=sender_email,
        sender_name=_decode_header(sender_name).strip(),
        subject=_decode_header(message.get("Subject")).strip() or "(no subject)",
        body=body,
        attachments=attachments,
    )
