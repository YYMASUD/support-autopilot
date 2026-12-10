from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlalchemy import select

from app import constants as c
from app.config import Settings
from app.models import Classification, Ticket
from app.services.order_lookup import (
    HttpOrderLookup,
    OrderInfo,
    OrderLookupError,
)
from tests.conftest import send

ORDER_BODY = "Where is my order? It still hasn't arrived. Order number 12345."


class FakeLookup:
    def __init__(self, info=None, error: bool = False):
        self.info = info
        self.error = error
        self.calls: list[tuple[str, str | None]] = []

    async def lookup(self, order_id: str, email: str | None = None):
        self.calls.append((order_id, email))
        if self.error:
            raise OrderLookupError("provider down")
        return self.info


def test_successful_lookup_enriches_reply(client):
    lookup = FakeLookup(
        OrderInfo(
            order_id="12345",
            status="Shipped",
            carrier="DHL",
            tracking_number="TRK-9988",
            estimated_delivery="12 Dec 2026",
        )
    )
    client.app.state.order_lookup = lookup

    ticket = send(client, ORDER_BODY).json()["ticket"]

    assert lookup.calls == [("12345", "customer@example.com")]
    assert ticket["status"] == c.STATUS_AUTO_REPLIED
    assert "Order 12345 status: Shipped." in ticket["reply_preview"]
    assert "Carrier: DHL." in ticket["reply_preview"]
    assert "Tracking: TRK-9988." in ticket["reply_preview"]

    with client.app.state.session_factory() as session:
        classification = session.scalar(select(Classification))
        assert classification.raw_json["order_lookup"]["status"] == "Shipped"


def test_unknown_order_escalates_instead_of_guessing(client):
    client.app.state.order_lookup = FakeLookup(None)
    ticket = send(client, ORDER_BODY).json()["ticket"]

    assert ticket["status"] == c.STATUS_NEEDS_HUMAN
    assert "order_lookup_failed" in ticket["escalation_reasons"]
    assert ticket["reply_preview"] is None


def test_lookup_failure_fails_closed(client):
    client.app.state.order_lookup = FakeLookup(error=True)
    ticket = send(client, ORDER_BODY).json()["ticket"]

    assert ticket["status"] == c.STATUS_NEEDS_HUMAN
    assert "order_lookup_error" in ticket["escalation_reasons"]
    assert ticket["reply_preview"] is None

    with client.app.state.session_factory() as session:
        stored = session.scalar(select(Ticket))
        assert stored.status == c.STATUS_NEEDS_HUMAN


def test_lookup_only_runs_for_order_status(client):
    lookup = FakeLookup(OrderInfo(order_id="1", status="Shipped"))
    client.app.state.order_lookup = lookup

    send(client, "How long does shipping take to Germany? What are your delivery times?")
    assert lookup.calls == []


def http_lookup(handler):
    settings = Settings(
        _env_file=None,
        order_lookup_url="https://orders.example/lookup",
        order_lookup_token="token-123",
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return HttpOrderLookup(settings, client=client), client


def test_http_lookup_parses_order():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content
        return httpx.Response(
            200,
            json={
                "found": True,
                "order": {
                    "status": "In transit",
                    "carrier": "UPS",
                    "tracking": "1Z999",
                    "eta": "2026-12-14",
                },
            },
        )

    lookup, client = http_lookup(handler)
    info = asyncio.run(lookup.lookup("12345", "sam@example.com"))
    asyncio.run(client.aclose())

    assert seen["auth"] == "Bearer token-123"
    assert b"12345" in seen["body"]
    assert info is not None
    assert info.status == "In transit"
    assert info.carrier == "UPS"
    assert info.tracking_number == "1Z999"
    assert info.estimated_delivery == "2026-12-14"


def test_http_lookup_not_found_and_errors():
    lookup, client = http_lookup(lambda request: httpx.Response(404))
    assert asyncio.run(lookup.lookup("404")) is None
    asyncio.run(client.aclose())

    lookup, client = http_lookup(lambda request: httpx.Response(500))
    with pytest.raises(OrderLookupError):
        asyncio.run(lookup.lookup("500"))
    asyncio.run(client.aclose())

    lookup, client = http_lookup(lambda request: httpx.Response(200, content=b"not json"))
    with pytest.raises(OrderLookupError):
        asyncio.run(lookup.lookup("bad"))
    asyncio.run(client.aclose())
