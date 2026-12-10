from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL")

pytestmark = pytest.mark.skipif(not POSTGRES_URL, reason="TEST_POSTGRES_URL is not configured")


def test_postgres_end_to_end():
    settings = Settings(
        _env_file=None,
        database_url=POSTGRES_URL,
        provider="heuristic",
        admin_api_key="pg-key",
        delivery_worker_enabled=False,
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.post(
            "/webhooks/inbound",
            json={
                "customer_name": "Pg",
                "customer_email": "pg@example.com",
                "body": ("Where is my order? It still hasn't arrived. Order number 90001."),
            },
        )
        assert response.status_code == 201
        ticket = response.json()["ticket"]
        assert ticket["status"] == "auto_replied"
        assert "90001" in ticket["reply_preview"]

        stats = client.get("/stats", headers={"X-API-Key": "pg-key"})
        assert stats.status_code == 200
        assert stats.json()["total_tickets"] >= 1
