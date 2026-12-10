from __future__ import annotations

import asyncio

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import constants as c
from app.config import Settings
from app.email.imap import ImapPoller
from app.email.ingest import EmailIngestor
from app.email.parser import InboundEmail, parse_email
from app.email.sender import EmailSender
from app.email.worker import poll_once
from app.main import create_app
from app.models import Message, OutboundDelivery, Ticket
from app.services.delivery import DeliveryService

RAW_EMAIL = b"""From: Alice <alice@example.com>
To: support@shop.test
Subject: Where is my order?
Message-ID: <msg-1@example.com>
MIME-Version: 1.0
Content-Type: text/plain; charset="utf-8"

Hi, where is my order? It hasn't arrived. Order number 12345.

On Tue, someone wrote:
> Where is it?
> Thanks
"""


class FakeSender:
    available = True

    def __init__(self):
        self.sent: list[dict] = []

    def send(self, payload: dict) -> int:
        self.sent.append(payload)
        return 250


def email_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "email_enabled": True,
            "email_address": "support@shop.test",
            "email_from_name": "Shop Support",
            "smtp_host": "smtp.test",
            "smtp_port": 587,
            "imap_host": "imap.test",
            "imap_port": 993,
            "imap_username": "support@shop.test",
            "imap_password": "secret",
            "delivery_worker_enabled": False,
        }
    )


def make_email_app(settings: Settings, sender: FakeSender | None = None):
    configured = email_settings(settings)
    app = create_app(configured)
    sender = sender or FakeSender()
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    app.state.delivery = DeliveryService(
        configured,
        app.state.session_factory,
        client=client,
        email_sender=sender,
    )
    return app, sender, client


def ingest(app, email: InboundEmail):
    async def run():
        with app.state.session_factory() as session:
            ingestor = EmailIngestor(
                session=session,
                classifier=app.state.classifier,
                settings=app.state.settings,
                delivery=app.state.delivery,
            )
            return await ingestor.ingest(email)

    return asyncio.run(run())


def test_parse_email_strips_quotes_and_extracts_thread_fields(settings):
    email = parse_email(RAW_EMAIL, email_settings(settings))

    assert email is not None
    assert email.message_id == "<msg-1@example.com>"
    assert email.sender_email == "alice@example.com"
    assert email.sender_name == "Alice"
    assert email.subject == "Where is my order?"
    assert "Order number 12345" in email.body
    assert "Where is it?" not in email.body


def test_parse_email_ignores_loops_and_own_address(settings):
    configured = email_settings(settings)
    auto_submitted = RAW_EMAIL.replace(
        b"Message-ID: <msg-1@example.com>",
        b"Message-ID: <msg-auto@example.com>\nAuto-Submitted: auto-replied",
    )
    assert parse_email(auto_submitted, configured) is None

    own = RAW_EMAIL.replace(b"alice@example.com", b"support@shop.test")
    assert parse_email(own, configured) is None

    out_of_office = RAW_EMAIL.replace(
        b"Subject: Where is my order?",
        b"Subject: Automatic reply: Out of office",
    )
    assert parse_email(out_of_office, configured) is None


def test_html_only_email_is_converted_to_text(settings):
    raw = b"""From: Bob <bob@example.com>
To: support@shop.test
Subject: Shipping
Message-ID: <html-1@example.com>
MIME-Version: 1.0
Content-Type: text/html; charset="utf-8"

<html><body><p>How long does shipping take?</p><p>Thanks</p></body></html>
"""
    email = parse_email(raw, email_settings(settings))
    assert email is not None
    assert "How long does shipping take?" in email.body
    assert "<p>" not in email.body


def test_email_ingest_creates_ticket_and_smtp_reply(settings):
    app, sender, client = make_email_app(settings)
    with TestClient(app):
        email = parse_email(RAW_EMAIL, app.state.settings)
        result = ingest(app, email)

        assert result.ticket.channel == "email"
        assert result.ticket.status == c.STATUS_AUTO_REPLIED
        assert result.duplicate is False

        with app.state.session_factory() as session:
            ticket = session.scalar(select(Ticket))
            assert ticket is not None
            assert ticket.channel == "email"
            message = session.scalar(select(Message).where(Message.direction == "in"))
            assert message.external_id == "<msg-1@example.com>"

            delivery = session.scalar(select(OutboundDelivery))
            assert delivery.transport == c.DELIVERY_TRANSPORT_SMTP
            assert delivery.status == c.DELIVERY_DELIVERED
            assert delivery.kind == "auto_reply"

        assert len(sender.sent) == 1
        sent = sender.sent[0]
        assert sent["to"] == "alice@example.com"
        assert sent["in_reply_to"] == "<msg-1@example.com>"
        assert "12345" in sent["body"]

    asyncio.run(client.aclose())


def test_email_thread_reply_escalates_existing_ticket(settings):
    app, sender, client = make_email_app(settings)
    with TestClient(app):
        first = parse_email(RAW_EMAIL, app.state.settings)
        result = ingest(app, first)
        ticket_id = result.ticket.public_id

        reply = InboundEmail(
            message_id="<msg-2@example.com>",
            in_reply_to="<msg-1@example.com>",
            references=["<msg-1@example.com>"],
            sender_email="alice@example.com",
            sender_name="Alice",
            subject="Re: Where is my order?",
            body="Any update on this?",
        )
        threaded = ingest(app, reply)

        assert threaded.ticket.public_id == ticket_id
        assert threaded.threaded is True
        assert threaded.ticket.status == c.STATUS_NEEDS_HUMAN
        assert "thread_reply" in threaded.ticket.escalation_reasons

        with app.state.session_factory() as session:
            assert session.scalar(select(func.count(Ticket.id))) == 1
            assert (
                session.scalar(select(func.count(Message.id)).where(Message.direction == "in")) == 2
            )

        assert len(sender.sent) == 1  # only the first auto-reply

    asyncio.run(client.aclose())


def test_duplicate_email_is_not_processed_twice(settings):
    app, sender, client = make_email_app(settings)
    with TestClient(app):
        email = parse_email(RAW_EMAIL, app.state.settings)
        first = ingest(app, email)
        second = ingest(app, email)

        assert first.duplicate is False
        assert second.duplicate is True
        assert second.ticket.public_id == first.ticket.public_id

        with app.state.session_factory() as session:
            assert session.scalar(select(func.count(Ticket.id))) == 1
            assert (
                session.scalar(select(func.count(Message.id)).where(Message.direction == "in")) == 1
            )

    asyncio.run(client.aclose())


def test_email_sender_builds_reply_headers(monkeypatch, settings):
    sent_messages = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def starttls(self):
            pass

        def login(self, username, password):
            pass

        def send_message(self, message):
            sent_messages.append(message)

    monkeypatch.setattr("app.email.sender.smtplib.SMTP", FakeSMTP)

    configured = email_settings(settings).model_copy(
        update={"smtp_starttls": False, "smtp_username": None}
    )
    sender = EmailSender(configured)
    code = sender.send(
        {
            "type": "auto_reply",
            "to": "alice@example.com",
            "subject": "Where is my order?",
            "body": "Hello Alice",
            "in_reply_to": "<msg-1@example.com>",
            "references": "<msg-1@example.com>",
        }
    )

    assert code == 250
    message = sent_messages[0]
    assert message["Subject"] == "Re: Where is my order?"
    assert message["In-Reply-To"] == "<msg-1@example.com>"
    assert message["Auto-Submitted"] == "auto-replied"
    assert "Hello Alice" in message.get_content()


def test_imap_poller_fetch_and_mark_seen(settings):
    stored: list[tuple] = []

    class FakeIMAP:
        def select(self, mailbox):
            return "OK", [b"1"]

        def uid(self, command, *args):
            if command == "search":
                return "OK", [b"1 2"]
            if command == "fetch":
                return "OK", [(b"1 (RFC822 {10}", RAW_EMAIL)]
            if command == "store":
                stored.append(args)
                return "OK", []
            raise AssertionError(command)

        def logout(self):
            return None

    poller = ImapPoller(email_settings(settings), connection_factory=lambda: FakeIMAP())
    batch = poller.fetch(limit=1)
    assert len(batch) == 1
    assert batch[0][1] == RAW_EMAIL

    poller.mark_seen(["2"])
    assert stored and stored[0][0] == "2"


def test_poll_once_processes_and_marks_seen(settings):
    app, sender, client = make_email_app(settings)
    seen: list[str] = []

    class FakePoller:
        def fetch(self, limit=None):
            return [("7", RAW_EMAIL)]

        def mark_seen(self, uids):
            seen.extend(uids)

    with TestClient(app):
        stats = asyncio.run(
            poll_once(
                app.state.settings,
                app.state.session_factory,
                app.state.classifier,
                app.state.delivery,
                poller=FakePoller(),
            )
        )

        assert stats["fetched"] == 1
        assert stats["processed"] == 1
        assert stats["errors"] == 0
        assert seen == ["7"]
        assert len(sender.sent) == 1

        with app.state.session_factory() as session:
            assert session.scalar(select(func.count(Ticket.id))) == 1

    asyncio.run(client.aclose())
