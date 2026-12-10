from __future__ import annotations

import contextlib
import imaplib
import logging
from collections.abc import Callable

from app.config import Settings
from app.email.oauth import build_oauth_provider

logger = logging.getLogger(__name__)


class ImapPoller:
    """Fetches unseen messages with imaplib. Blocking; call via a thread."""

    def __init__(
        self,
        settings: Settings,
        connection_factory: Callable[[], imaplib.IMAP4] | None = None,
        token_provider=None,
    ):
        self.settings = settings
        self._token_provider = token_provider or build_oauth_provider(settings)
        self._connection_factory = connection_factory or self._connect

    def _connect(self):
        settings = self.settings
        if not settings.imap_host:
            raise RuntimeError("IMAP_HOST is not configured")
        if not settings.imap_username:
            raise RuntimeError("IMAP_USERNAME is not configured")

        client_class = imaplib.IMAP4_SSL if settings.imap_ssl else imaplib.IMAP4
        client = client_class(settings.imap_host, settings.imap_port)
        if self._token_provider is not None:
            auth_string = self._token_provider.xoauth2_string(settings.imap_username)
            client.authenticate("XOAUTH2", lambda challenge: auth_string.encode("utf-8"))
        else:
            client.login(settings.imap_username, settings.imap_password or "")
        return client

    def _select(self, client) -> None:
        status, _ = client.select(self.settings.imap_mailbox)
        if status != "OK":
            raise RuntimeError(f"could not select mailbox {self.settings.imap_mailbox}")

    @staticmethod
    def _raw_message(parts) -> bytes | None:
        for item in parts or []:
            if (
                isinstance(item, tuple)
                and len(item) >= 2
                and isinstance(item[1], (bytes, bytearray))
            ):
                return bytes(item[1])
        return None

    def fetch(self, limit: int | None = None) -> list[tuple[str, bytes]]:
        client = self._connection_factory()
        try:
            self._select(client)
            status, data = client.uid("search", None, "UNSEEN")
            if status != "OK":
                raise RuntimeError("IMAP search failed")

            raw_uids = data[0].split() if data and data[0] else []
            if limit:
                raw_uids = raw_uids[-limit:]

            results: list[tuple[str, bytes]] = []
            for raw_uid in raw_uids:
                status, parts = client.uid("fetch", raw_uid, "(RFC822)")
                if status != "OK":
                    logger.warning("Could not fetch IMAP message %s", raw_uid)
                    continue
                raw = self._raw_message(parts)
                if raw is None:
                    continue
                uid = (
                    raw_uid.decode("ascii", errors="ignore")
                    if isinstance(raw_uid, bytes)
                    else str(raw_uid)
                )
                results.append((uid, raw))
            return results
        finally:
            with contextlib.suppress(Exception):
                client.logout()

    def mark_seen(self, uids: list[str]) -> None:
        if not uids:
            return
        client = self._connection_factory()
        try:
            self._select(client)
            for uid in uids:
                client.uid("store", uid, "+FLAGS", "(\\Seen)")
        finally:
            with contextlib.suppress(Exception):
                client.logout()
