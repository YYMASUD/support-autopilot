from __future__ import annotations

import asyncio
import re

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import constants as c
from app.models import CsatResponse, OutboundDelivery, Ticket
from tests.conftest import send
from tests.test_email import make_email_app

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


def close_ticket(client, public_id: str):
    return client.patch(
        f"/tickets/{public_id}",
        json={"status": c.STATUS_CLOSED},
        headers={"X-API-Key": "test-admin-key"},
    )


def survey_token(client, public_id: str) -> str:
    with client.app.state.session_factory() as session:
        ticket = session.scalar(select(Ticket).where(Ticket.public_id == public_id))
        survey = session.scalar(select(CsatResponse).where(CsatResponse.ticket_id == ticket.id))
        assert survey is not None
        return survey.token


def test_closing_ticket_creates_one_survey(client):
    ticket = send(
        client,
        "I want a refund for a damaged item.",
        customer_email="csat@example.com",
    ).json()["ticket"]

    assert close_ticket(client, ticket["public_id"]).status_code == 200
    assert close_ticket(client, ticket["public_id"]).status_code == 200

    with client.app.state.session_factory() as session:
        assert session.scalar(select(func.count(CsatResponse.id))) == 1


def test_public_survey_submission_and_stats(client):
    ticket = send(
        client,
        "I want a refund for a damaged item.",
        customer_email="csat@example.com",
    ).json()["ticket"]
    close_ticket(client, ticket["public_id"])
    token = survey_token(client, ticket["public_id"])

    page = client.get(f"/csat/{token}")
    assert page.status_code == 200
    assert "How did we do?" in page.text
    csrf = CSRF_RE.search(page.text).group(1)

    submitted = client.post(
        f"/csat/{token}",
        data={"score": 5, "comment": "Fast and friendly", "csrf_token": csrf},
    )
    assert submitted.status_code == 200
    assert "Thank you" in submitted.text

    with client.app.state.session_factory() as session:
        survey = session.scalar(select(CsatResponse).where(CsatResponse.token == token))
        assert survey.score == 5
        assert survey.comment == "Fast and friendly"
        assert survey.submitted_at is not None

    stats = client.get("/stats", headers={"X-API-Key": "test-admin-key"}).json()
    assert stats["csat"]["sent"] == 1
    assert stats["csat"]["responses"] == 1
    assert stats["csat"]["avg_score"] == 5.0
    assert stats["csat"]["response_rate"] == 1.0

    # A second submission does not overwrite the first.
    page = client.get(f"/csat/{token}")
    assert "Thank you" in page.text
    again = client.post(
        f"/csat/{token}",
        data={"score": 1, "comment": "changed", "csrf_token": csrf},
    )
    assert again.status_code == 200
    with client.app.state.session_factory() as session:
        survey = session.scalar(select(CsatResponse).where(CsatResponse.token == token))
        assert survey.score == 5


def test_survey_requires_csrf_and_valid_score(client):
    ticket = send(
        client,
        "I want a refund for a damaged item.",
        customer_email="csat@example.com",
    ).json()["ticket"]
    close_ticket(client, ticket["public_id"])
    token = survey_token(client, ticket["public_id"])

    assert client.post(f"/csat/{token}", data={"score": 5}).status_code == 403

    page = client.get(f"/csat/{token}")
    csrf = CSRF_RE.search(page.text).group(1)
    invalid = client.post(
        f"/csat/{token}",
        data={"score": 9, "csrf_token": csrf},
    )
    assert invalid.status_code == 422
    assert "between 1 and 5" in invalid.text


def test_missing_survey_returns_404(client):
    response = client.get("/csat/not-a-real-token")
    assert response.status_code == 404
    assert "Survey not found" in response.text


def test_email_ticket_gets_survey_link(settings):
    app, sender, http_client = make_email_app(settings)
    app.state.settings.public_base_url = "https://support.example"

    with TestClient(app) as client:
        ticket = client.post(
            "/webhooks/inbound",
            json={
                "channel": "email",
                "external_id": "<csat-email@example.com>",
                "customer_name": "Sam",
                "customer_email": "sam@example.com",
                "subject": "Refund request",
                "body": "I want a refund for a damaged item.",
            },
        ).json()["ticket"]

        close_ticket(client, ticket["public_id"])
        asyncio.run(app.state.delivery.dispatch_due(limit=10))

        with app.state.session_factory() as session:
            survey = session.scalar(select(CsatResponse))
            assert survey is not None
            assert survey.sent_at is not None
            delivery = session.scalar(
                select(OutboundDelivery).where(OutboundDelivery.kind == "survey")
            )
            assert delivery.transport == c.DELIVERY_TRANSPORT_SMTP
            assert delivery.status == c.DELIVERY_DELIVERED

    sent = [payload for payload in sender.sent if payload.get("type") == "csat_survey"]
    assert len(sent) == 1
    assert f"https://support.example/csat/{survey.token}" in sent[0]["body"]
    asyncio.run(http_client.aclose())
