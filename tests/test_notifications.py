from __future__ import annotations

import asyncio
import hashlib
import hmac
import json

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import constants as c
from app.main import create_app
from app.models import OutboundDelivery
from app.services.delivery import DeliveryService
from tests.conftest import send


def configure(settings, handler, **updates):
    configured = settings.model_copy(
        update={
            "outbound_webhook_url": "https://hooks.example/outbound",
            "escalation_webhook_url": "https://hooks.example/escalation",
            "outbound_webhook_secret": "hook-secret",
            "delivery_worker_enabled": False,
            "delivery_immediate_dispatch": True,
            **updates,
        }
    )
    app = create_app(configured)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.state.delivery = DeliveryService(configured, app.state.session_factory, client=client)
    return app, client


def test_auto_reply_and_escalation_are_delivered(settings):
    received: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(
            {
                "url": str(request.url),
                "secret": request.headers.get("x-support-secret"),
                "signature": request.headers.get("x-support-signature"),
                "payload": json.loads(request.content),
                "body": request.content,
            }
        )
        return httpx.Response(200, json={"ok": True})

    app, client = configure(settings, handler)
    with TestClient(app) as http:
        send(
            http,
            "Where is my order? It still hasn't arrived. Order number 12345.",
            customer_email="auto@example.com",
            customer_name="Sam",
        )
        send(
            http,
            "I was charged twice, this is urgent and unacceptable.",
            customer_email="human@example.com",
            customer_name="Alex",
        )

    asyncio.run(client.aclose())

    assert len(received) == 2
    reply, escalation = received

    assert reply["url"] == "https://hooks.example/outbound"
    assert reply["secret"] == "hook-secret"
    expected_signature = (
        "sha256=" + hmac.new(b"hook-secret", reply["body"], hashlib.sha256).hexdigest()
    )
    assert reply["signature"] == expected_signature
    assert reply["payload"]["type"] == "auto_reply"
    assert reply["payload"]["to"]["email"] == "auto@example.com"
    assert "12345" in reply["payload"]["body"]
    assert reply["payload"]["category"] == c.ORDER_STATUS

    assert escalation["url"] == "https://hooks.example/escalation"
    assert escalation["payload"]["type"] == "escalation"
    assert escalation["payload"]["priority"] == "high"
    assert escalation["payload"]["reasons"]


def test_duplicate_does_not_notify_twice(settings):
    received: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(json.loads(request.content))
        return httpx.Response(200)

    app, client = configure(settings, handler)
    with TestClient(app) as http:
        send(http, "How long does shipping take?", customer_email="dup@example.com")
        send(http, "How long does shipping take?", customer_email="dup@example.com")

    asyncio.run(client.aclose())
    assert len(received) == 1


def test_failed_delivery_is_retried_via_api(settings):
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(500, json={"error": "down"})
        return httpx.Response(200, json={"ok": True})

    app, client = configure(settings, handler)
    with TestClient(app) as http:
        response = send(
            http,
            "Where is my order? It still hasn't arrived. Order number 12345.",
            customer_email="resilient@example.com",
        )
        assert response.status_code == 201
        assert response.json()["ticket"]["status"] == c.STATUS_AUTO_REPLIED

        with app.state.session_factory() as session:
            delivery = session.scalar(select(OutboundDelivery))
            assert delivery is not None
            assert delivery.status == c.DELIVERY_PENDING
            assert delivery.attempts == 1
            assert delivery.last_error is not None
            delivery_id = delivery.id

        listing = http.get("/deliveries", headers={"X-API-Key": "test-admin-key"})
        assert listing.status_code == 200
        assert listing.json()["total"] == 1
        assert listing.json()["items"][0]["kind"] == "reply"
        assert (
            http.get(
                "/deliveries?status=bogus", headers={"X-API-Key": "test-admin-key"}
            ).status_code
            == 422
        )

        retry = http.post(
            f"/deliveries/{delivery_id}/retry", headers={"X-API-Key": "test-admin-key"}
        )
        assert retry.status_code == 200
        assert retry.json()["status"] == c.DELIVERY_DELIVERED
        assert attempts["count"] == 2

    asyncio.run(client.aclose())


def test_dead_letter_after_max_attempts(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    app, client = configure(settings, handler, delivery_max_attempts=1)
    with TestClient(app) as http:
        send(
            http,
            "I was charged twice, this is urgent.",
            customer_email="dead@example.com",
        )
        with app.state.session_factory() as session:
            delivery = session.scalar(select(OutboundDelivery))
            assert delivery is not None
            assert delivery.status == c.DELIVERY_DEAD_LETTER
            assert delivery.attempts == 1

    asyncio.run(client.aclose())


def test_agent_reply_is_delivered(settings):
    received: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    app, client = configure(settings, handler)
    with TestClient(app) as http:
        ticket = send(
            http,
            "I was charged twice, this is urgent.",
            customer_email="agentreply@example.com",
        ).json()["ticket"]
        received.clear()

        reply = http.post(
            f"/tickets/{ticket['public_id']}/reply",
            json={"body": "We have refunded the duplicate charge."},
            headers={"X-API-Key": "test-admin-key"},
        )
        assert reply.status_code == 200

    asyncio.run(client.aclose())

    assert len(received) == 1
    payload = received[0]
    assert payload["type"] == "agent_reply"
    assert payload["author"] == "agent"
    assert payload["body"] == "We have refunded the duplicate charge."
    assert payload["ticket_id"] == ticket["public_id"]


def test_slack_and_telegram_escalation_alerts(settings):
    received: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append({"url": str(request.url), "payload": json.loads(request.content)})
        return httpx.Response(200, json={"ok": True})

    configured = settings.model_copy(
        update={
            "outbound_webhook_url": None,
            "escalation_webhook_url": None,
            "slack_webhook_url": "https://hooks.slack.test/services/123",
            "telegram_bot_token": "BOT-TOKEN",
            "telegram_chat_id": "-100123",
            "public_base_url": "https://inbox.example",
            "delivery_worker_enabled": False,
        }
    )
    app = create_app(configured)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.state.delivery = DeliveryService(configured, app.state.session_factory, client=client)

    with TestClient(app) as http:
        send(http, "Where is my order? It still hasn't arrived. Order number 12345.")
        with app.state.session_factory() as session:
            assert session.scalar(select(OutboundDelivery)) is None

        ticket = send(
            http,
            "I was charged twice, this is urgent and unacceptable.",
            customer_email="alert@example.com",
        ).json()["ticket"]

        with app.state.session_factory() as session:
            deliveries = list(
                session.scalars(select(OutboundDelivery).order_by(OutboundDelivery.id))
            )

    asyncio.run(client.aclose())

    assert {delivery.transport for delivery in deliveries} == {"slack", "telegram"}
    assert all(delivery.status == c.DELIVERY_DELIVERED for delivery in deliveries)

    slack = next(item for item in received if "slack.test" in item["url"])
    assert slack["payload"]["blocks"][0]["text"]["text"] == "New support escalation"
    assert f"/ui/tickets/{ticket['public_id']}" in json.dumps(slack["payload"])
    assert "urgent_message" in json.dumps(slack["payload"])

    telegram = next(item for item in received if "api.telegram.org" in item["url"])
    assert telegram["url"].endswith("/botBOT-TOKEN/sendMessage")
    assert telegram["payload"]["chat_id"] == "-100123"
    assert "Open in inbox" in telegram["payload"]["text"]
    assert "urgent_message" in telegram["payload"]["text"]


def test_slack_failure_stays_retryable(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "slack down"})

    configured = settings.model_copy(
        update={
            "slack_webhook_url": "https://hooks.slack.test/services/123",
            "delivery_worker_enabled": False,
        }
    )
    app = create_app(configured)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.state.delivery = DeliveryService(configured, app.state.session_factory, client=client)

    with TestClient(app) as http:
        send(
            http,
            "I was charged twice, this is urgent.",
            customer_email="retry@example.com",
        )
        with app.state.session_factory() as session:
            delivery = session.scalar(select(OutboundDelivery))
            assert delivery.transport == c.DELIVERY_TRANSPORT_SLACK
            assert delivery.status == c.DELIVERY_PENDING
            assert delivery.attempts == 1

    asyncio.run(client.aclose())


def test_no_webhooks_when_unconfigured(settings):
    # Default settings have no webhook URLs; this asserts the no-op path is safe.
    app = create_app(settings)
    with TestClient(app) as http:
        response = send(http, "How long does shipping take?", customer_email="quiet@example.com")
        assert response.status_code == 201
        with app.state.session_factory() as session:
            assert session.scalar(select(OutboundDelivery)) is None
