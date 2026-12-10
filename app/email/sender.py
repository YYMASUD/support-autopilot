from __future__ import annotations

import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from app.config import Settings
from app.email.oauth import build_oauth_provider


class EmailSender:
    """Synchronous SMTP sender. DeliveryService runs it in a worker thread."""

    def __init__(self, settings: Settings, token_provider=None):
        self.settings = settings
        self._oauth = token_provider or build_oauth_provider(settings)

    @property
    def available(self) -> bool:
        return bool(
            self.settings.email_enabled and self.settings.smtp_host and self.settings.email_address
        )

    def send(self, payload: dict) -> int:
        sender = self.settings.email_address
        if not sender:
            raise RuntimeError("EMAIL_ADDRESS is not configured")

        message = EmailMessage()
        message["From"] = formataddr((self.settings.email_from_name, sender))
        message["To"] = payload["to"]
        message["Subject"] = _reply_subject(payload.get("subject"))

        if payload.get("in_reply_to"):
            message["In-Reply-To"] = payload["in_reply_to"]
        references = " ".join(
            part for part in (payload.get("references"), payload.get("in_reply_to")) if part
        ).strip()
        if references:
            message["References"] = references

        message["X-Mailer"] = "Support Autopilot"
        if payload.get("type") == "auto_reply":
            message["Auto-Submitted"] = "auto-replied"

        message.set_content(payload["body"])

        with self._connect() as smtp:
            smtp.send_message(message)
        return 250

    def _connect(self):
        settings = self.settings
        if not settings.smtp_host:
            raise RuntimeError("SMTP_HOST is not configured")

        if settings.smtp_ssl:
            client = smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=settings.email_timeout_seconds,
            )
        else:
            client = smtplib.SMTP(
                settings.smtp_host,
                settings.smtp_port,
                timeout=settings.email_timeout_seconds,
            )

        if not settings.smtp_ssl and settings.smtp_starttls:
            client.starttls()
        if self._oauth is not None:
            username = settings.smtp_username or settings.email_address or ""
            client.auth("XOAUTH2", lambda challenge: self._oauth.xoauth2_string(username))
        elif settings.smtp_username:
            client.login(
                settings.smtp_username,
                settings.smtp_password or "",
            )
        return client


def _reply_subject(subject: str | None) -> str:
    value = (subject or "Your support request").strip()
    if re.match(r"^(re|fwd)\s*:", value, re.IGNORECASE):
        return value
    return f"Re: {value}"
