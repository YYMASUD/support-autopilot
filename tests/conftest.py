from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ADMIN_KEY = "test-admin-key"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        provider="heuristic",
        admin_api_key=ADMIN_KEY,
        log_level="WARNING",
        delivery_worker_enabled=False,
        session_secret="test-session-secret",
        bootstrap_admin_email="owner@example.com",
        bootstrap_admin_password="test-password",
    )


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def admin_headers() -> dict[str, str]:
    return {"X-API-Key": ADMIN_KEY}


def send(client: TestClient, body: str, **overrides):
    payload = {
        "channel": "webhook",
        "customer_email": "customer@example.com",
        "customer_name": "Alex",
        "body": body,
    }
    payload.update(overrides)
    return client.post("/webhooks/inbound", json=payload)
