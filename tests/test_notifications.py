from __future__ import annotations

import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from app import constants as c
from app.main import create_app
from app.services.notifier import Notifier
from tests.conftest import send


def configure(app_factory_settings, handler):
    settings = app_factory_settings.model_copy(
        update={
            "outbound_webhook_url": "https://hooks.example/outbound",
            "escalation_webhook_url": "https://hooks.example/escalation",
            "outbound_webhook_secret": "hook-secret",
        }
    )
    app = create_app(settings)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.state.notifier = Notifier(settings, client=client)
    return app, client


def test_auto_reply_and_escalation_are_delivered(settings):
    received: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(
            {
                "url": str(request.url),
                "secret": request.headers.get("x-support-secret"),
                "payload": json.loads(request.content),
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


def test_failed_delivery_does_not_break_ingestion(settings):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "down"})

    app, client = configure(settings, handler)
    with TestClient(app) as http:
        response = send(
            http,
            "Where is my order? It still hasn't arrived. Order number 12345.",
            customer_email="resilient@example.com",
        )

    asyncio.run(client.aclose())
    assert response.status_code == 201
    assert response.json()["ticket"]["status"] == c.STATUS_AUTO_REPLIED


def test_no_webhooks_when_unconfigured(settings):
    # Default settings have no webhook URLs; this asserts the no-op path is safe.
    app = create_app(settings)
    with TestClient(app) as http:
        response = send(http, "How long does shipping take?", customer_email="quiet@example.com")
    assert response.status_code == 201
