from __future__ import annotations

import re

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import constants as c
from app.core.rate_limit import SlidingWindowLimiter
from app.main import create_app
from app.models import Message, ReplyTemplate, Ticket, User
from tests.conftest import send

OWNER_EMAIL = "owner@example.com"
OWNER_PASSWORD = "test-password"
CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf_token(html: str) -> str:
    match = CSRF_RE.search(html)
    assert match, "page did not contain a CSRF token"
    return match.group(1)


def login(client: TestClient, email: str = OWNER_EMAIL, password: str = OWNER_PASSWORD):
    page = client.get("/ui/login")
    token = csrf_token(page.text)
    return client.post(
        "/ui/login",
        data={
            "email": email,
            "password": password,
            "csrf_token": token,
            "next": "/ui",
        },
        follow_redirects=False,
    )


def auth_token(client: TestClient, path: str = "/ui") -> str:
    response = client.get(path)
    assert response.status_code == 200
    return csrf_token(response.text)


def test_ui_requires_login(client):
    response = client.get("/ui", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/ui/login?next=/ui"

    tickets = client.get("/ui/tickets", follow_redirects=False)
    assert tickets.status_code == 303
    assert tickets.headers["location"].startswith("/ui/login")


def test_login_rejects_bad_credentials(client):
    response = login(client, password="wrong-password")
    assert response.status_code == 401
    assert "Invalid email or password" in response.text

    dashboard = client.get("/ui", follow_redirects=False)
    assert dashboard.status_code == 303


def test_login_dashboard_and_logout(client):
    response = login(client)
    assert response.status_code == 303
    assert response.headers["location"] == "/ui"

    dashboard = client.get("/ui")
    assert dashboard.status_code == 200
    assert "Good to see you" in dashboard.text
    assert "Needs human" in dashboard.text

    token = auth_token(client)
    logout = client.post("/ui/logout", data={"csrf_token": token}, follow_redirects=False)
    assert logout.status_code == 303
    assert client.get("/ui", follow_redirects=False).status_code == 303


def test_login_blocks_open_redirect(client):
    page = client.get("/ui/login")
    token = csrf_token(page.text)
    response = client.post(
        "/ui/login",
        data={
            "email": OWNER_EMAIL,
            "password": OWNER_PASSWORD,
            "csrf_token": token,
            "next": "https://evil.example/phish",
        },
        follow_redirects=False,
    )
    assert response.headers["location"] == "/ui"


def test_csrf_is_required_for_mutations(client):
    login(client)
    response = client.post("/ui/logout", data={}, follow_redirects=False)
    assert response.status_code == 403


def test_ticket_list_search_and_detail(client):
    auto_ticket = send(
        client,
        "Where is my order? It still hasn't arrived. Order number 12345.",
        customer_email="sam@example.com",
    ).json()["ticket"]
    escalated = send(
        client,
        "I was charged twice, this is urgent and unacceptable.",
        customer_email="alex@example.com",
    ).json()["ticket"]

    login(client)

    listing = client.get("/ui/tickets")
    assert listing.status_code == 200
    assert "Where is my order" in listing.text
    assert "I was charged twice" in listing.text

    filtered = client.get("/ui/tickets?status=needs_human")
    assert filtered.status_code == 200
    assert "I was charged twice" in filtered.text
    assert "Where is my order" not in filtered.text

    search = client.get("/ui/tickets?q=sam@example.com")
    assert search.status_code == 200
    assert auto_ticket["public_id"] in search.text

    detail = client.get(f"/ui/tickets/{escalated['public_id']}")
    assert detail.status_code == 200
    assert "I was charged twice" in detail.text
    assert "urgent_message" in detail.text
    assert "Billing" in detail.text or "billing" in detail.text

    missing = client.get("/ui/tickets/does-not-exist")
    assert missing.status_code == 404
    assert "Ticket not found" in missing.text


def test_agent_reply_and_status_update(client):
    ticket = send(
        client,
        "I want a refund for a damaged item.",
        customer_email="refund@example.com",
    ).json()["ticket"]
    login(client)
    token = auth_token(client, f"/ui/tickets/{ticket['public_id']}")

    reply = client.post(
        f"/ui/tickets/{ticket['public_id']}/reply",
        data={"body": "We have processed your refund.", "csrf_token": token},
        follow_redirects=False,
    )
    assert reply.status_code == 303

    detail = client.get(f"/ui/tickets/{ticket['public_id']}")
    assert "We have processed your refund." in detail.text
    assert "Open" in detail.text

    token = auth_token(client, f"/ui/tickets/{ticket['public_id']}")
    update = client.post(
        f"/ui/tickets/{ticket['public_id']}/status",
        data={
            "status": c.STATUS_CLOSED,
            "category": c.RETURNS_REFUNDS,
            "priority": "low",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert update.status_code == 303

    with client.app.state.session_factory() as session:
        stored = session.scalar(select(Ticket).where(Ticket.public_id == ticket["public_id"]))
        assert stored.status == c.STATUS_CLOSED
        assert stored.priority == "low"
        assert session.scalar(
            select(Message).where(Message.ticket_id == stored.id, Message.author == "agent")
        )


def test_empty_reply_is_rejected(client):
    ticket = send(client, "Hello, I need help.", customer_email="empty@example.com").json()[
        "ticket"
    ]
    login(client)
    token = auth_token(client, f"/ui/tickets/{ticket['public_id']}")
    response = client.post(
        f"/ui/tickets/{ticket['public_id']}/reply",
        data={"body": "   ", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    detail = client.get(f"/ui/tickets/{ticket['public_id']}")
    assert "Reply cannot be empty" in detail.text


def test_template_editing_changes_policy(client):
    login(client)
    token = auth_token(client, "/ui/replies")
    response = client.post(
        f"/ui/replies/{c.ORDER_STATUS}",
        data={
            "body_template": "Hi {{customer_name}}, checking order {{order_id}}.",
            "active": "on",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    with client.app.state.session_factory() as session:
        template = session.scalar(
            select(ReplyTemplate).where(ReplyTemplate.category == c.ORDER_STATUS)
        )
        assert template.body_template.startswith("Hi {{customer_name}}")
        assert template.auto_send is False
        assert template.active is True

    ticket = send(
        client,
        "Where is my order? It still hasn't arrived. Order number 12345.",
        customer_email="disabled@example.com",
    ).json()["ticket"]
    assert ticket["status"] == c.STATUS_NEEDS_HUMAN
    assert "template_auto_send_disabled" in ticket["escalation_reasons"]


def test_settings_lists_team_and_owner_can_create_user(client):
    login(client)
    settings = client.get("/ui/settings")
    assert settings.status_code == 200
    assert "Team" in settings.text
    assert OWNER_EMAIL in settings.text

    token = auth_token(client, "/ui/settings")
    created = client.post(
        "/ui/settings/users",
        data={
            "name": "Agent Ali",
            "email": "ali@example.com",
            "password": "agent-password",
            "role": "agent",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    with client.app.state.session_factory() as session:
        user = session.scalar(select(User).where(User.email == "ali@example.com"))
        assert user is not None
        assert user.role == "agent"

    assert "ali@example.com" in client.get("/ui/settings").text


def test_agent_cannot_create_users(settings):
    app = create_app(settings)
    with TestClient(app) as client:
        with app.state.session_factory() as session:
            from app.services.users import create_user

            create_user(
                session,
                email="agent@example.com",
                name="Agent",
                password="agent-password",
                role="agent",
            )

        login(client, email="agent@example.com", password="agent-password")
        token = auth_token(client, "/ui/settings")
        response = client.post(
            "/ui/settings/users",
            data={
                "name": "Nope",
                "email": "nope@example.com",
                "password": "password-123",
                "role": "agent",
                "csrf_token": token,
            },
            follow_redirects=False,
        )
        assert response.status_code == 403


def test_inbox_escapes_customer_html(client):
    send(
        client,
        "Where is my order 12345? It hasn't arrived.",
        customer_email="xss@example.com",
        subject="<script>alert('xss')</script>",
    )
    login(client)
    listing = client.get("/ui/tickets")
    assert "<script>alert('xss')</script>" not in listing.text
    assert "&lt;script&gt;" in listing.text


def test_login_rate_limit(settings):
    app = create_app(settings)
    app.state.login_limiter = SlidingWindowLimiter(2)
    with TestClient(app) as client:
        for _ in range(2):
            assert login(client, password="wrong").status_code == 401
        blocked = login(client, password="wrong")
        assert blocked.status_code == 429
        assert "Too many login attempts" in blocked.text
