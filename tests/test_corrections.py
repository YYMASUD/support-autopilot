from __future__ import annotations

import json

from sqlalchemy import func, select

from app import constants as c
from app.models import ClassificationCorrection, Ticket
from tests.conftest import send
from tests.test_ui import auth_token, login

ADMIN = {"X-API-Key": "test-admin-key"}


def test_ui_category_change_records_correction(client):
    ticket = send(
        client,
        "I was charged twice, this is urgent and unacceptable.",
        customer_email="correct@example.com",
    ).json()["ticket"]
    assert ticket["category"] != c.SHIPPING_INFO

    login(client)
    token = auth_token(client, f"/ui/tickets/{ticket['public_id']}")
    response = client.post(
        f"/ui/tickets/{ticket['public_id']}/status",
        data={
            "status": c.STATUS_OPEN,
            "category": c.SHIPPING_INFO,
            "priority": "normal",
            "note": "Actually a shipping delay",
            "corrected_auto_reply": "no",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    with client.app.state.session_factory() as session:
        correction = session.scalar(select(ClassificationCorrection))
        assert correction is not None
        assert correction.original_category == ticket["category"]
        assert correction.corrected_category == c.SHIPPING_INFO
        assert correction.corrected_auto_reply is False
        assert correction.note == "Actually a shipping delay"
        assert correction.corrected_by == "Owner"

    detail = client.get(f"/ui/tickets/{ticket['public_id']}")
    assert "Corrections" in detail.text
    assert "Actually a shipping delay" in detail.text


def test_api_category_change_records_correction(client):
    ticket = send(
        client,
        "I want a refund for a damaged item.",
        customer_email="api-correction@example.com",
    ).json()["ticket"]

    response = client.patch(
        f"/tickets/{ticket['public_id']}",
        json={"category": c.ACCOUNT_ACCESS},
        headers=ADMIN,
    )
    assert response.status_code == 200

    with client.app.state.session_factory() as session:
        correction = session.scalar(select(ClassificationCorrection))
        assert correction.corrected_category == c.ACCOUNT_ACCESS
        assert correction.corrected_by == "api"
        stored = session.scalar(select(Ticket).where(Ticket.public_id == ticket["public_id"]))
        assert stored.category == c.ACCOUNT_ACCESS


def test_same_category_does_not_create_correction(client):
    ticket = send(
        client,
        "I want a refund for a damaged item.",
        customer_email="same@example.com",
    ).json()["ticket"]

    client.patch(
        f"/tickets/{ticket['public_id']}",
        json={"category": ticket["category"]},
        headers=ADMIN,
    )

    with client.app.state.session_factory() as session:
        assert session.scalar(select(func.count(ClassificationCorrection.id))) == 0


def test_corrections_export_and_stats(client):
    ticket = send(
        client,
        "I want a refund for a damaged item.",
        customer_email="export@example.com",
    ).json()["ticket"]
    client.patch(
        f"/tickets/{ticket['public_id']}",
        json={"category": c.BILLING_PAYMENT},
        headers=ADMIN,
    )

    assert client.get("/corrections").status_code == 401

    listing = client.get("/corrections", headers=ADMIN)
    assert listing.status_code == 200
    assert listing.json()[0]["corrected_category"] == c.BILLING_PAYMENT

    stats = client.get("/corrections/stats", headers=ADMIN).json()
    assert stats["total"] == 1
    assert stats["by_category"][c.BILLING_PAYMENT] == 1

    export = client.get("/corrections/export", headers=ADMIN)
    assert export.status_code == 200
    lines = [line for line in export.text.splitlines() if line.strip()]
    assert len(lines) == 1
    case = json.loads(lines[0])
    assert case["expected_category"] == c.BILLING_PAYMENT
    assert case["text"].startswith("I want a refund")
    assert case["source_ticket"] == ticket["public_id"]
    assert "expected_auto_reply" not in case
