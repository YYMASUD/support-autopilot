from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import send


def test_security_headers_are_set(client):
    response = client.get("/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"


def test_oversized_request_is_rejected(settings):
    configured = settings.model_copy(update={"max_request_bytes": 200})
    app = create_app(configured)
    with TestClient(app) as client:
        response = client.post("/webhooks/inbound", json={"body": "x" * 500})
    assert response.status_code == 413
    assert "exceeds" in response.json()["detail"]


def test_webhook_rate_limit(settings):
    configured = settings.model_copy(update={"rate_limit_per_minute": 2})
    app = create_app(configured)
    with TestClient(app) as client:
        assert send(client, "first message for rate limit").status_code == 201
        assert send(client, "second message for rate limit").status_code == 201
        blocked = send(client, "third message for rate limit")
        assert blocked.status_code == 429
        assert blocked.headers["Retry-After"] == "60"


def test_metrics_exposes_counters_and_gauges(client):
    send(client, "Where is my order? It still hasn't arrived. Order number 12345.")
    send(client, "I was charged twice, this is urgent and unacceptable.")

    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text

    assert "support_tickets_ingested_total" in body
    assert "support_auto_replies_total" in body
    assert "support_escalations_total" in body
    assert 'support_tickets_total{status="needs_human"}' in body
    assert "support_deliveries_total" in body
