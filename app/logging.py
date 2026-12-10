from __future__ import annotations

import logging

from app import constants as c


def redact(text: str) -> str:
    """Mask common PII before a string reaches the log stream."""

    text = c.EMAIL_RE.sub("[email]", text)
    text = c.CARD_RE.sub("[card]", text)
    text = c.PHONE_RE.sub("[phone]", text)
    return text


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:  # pragma: no cover - never break logging
            pass
        return True


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())

    # Request URLs can contain Slack/Telegram secrets; our own delivery logs cover
    # success and failure without exposing them.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        handler.addFilter(RedactionFilter())
        root.addHandler(handler)
        return

    for handler in root.handlers:
        if not any(isinstance(item, RedactionFilter) for item in handler.filters):
            handler.addFilter(RedactionFilter())
