from __future__ import annotations

from sqlalchemy import select

from app import constants as c
from app.models import KnowledgeArticle
from app.services.knowledge import find_knowledge_match, score_article
from tests.conftest import send


def test_seeded_articles_exist(client):
    with client.app.state.session_factory() as session:
        articles = list(session.scalars(select(KnowledgeArticle)))
    assert len(articles) >= 5
    assert {article.slug for article in articles} >= {
        "shipping-times",
        "sizing-and-fit",
        "stock-and-restocks",
    }


def test_shipping_question_uses_grounded_article_reply(client):
    ticket = send(
        client,
        "How long does shipping take to Germany? What are your delivery times?",
        customer_email="shipping@example.com",
    ).json()["ticket"]

    assert ticket["status"] == c.STATUS_AUTO_REPLIED
    assert "Standard delivery usually takes 3-5 business days" in ticket["reply_preview"]
    assert "We aim to dispatch" not in ticket["reply_preview"]


def test_low_confidence_match_falls_back_to_template(client):
    ticket = send(
        client,
        "Do you have the blue jacket in stock? Is it available in size M?",
        customer_email="product@example.com",
    ).json()["ticket"]

    assert ticket["status"] == c.STATUS_AUTO_REPLIED
    assert "Thanks for your interest!" in ticket["reply_preview"]


def test_knowledge_scoring_prefers_title(client):
    with client.app.state.session_factory() as session:
        articles = list(session.scalars(select(KnowledgeArticle)))
        by_slug = {article.slug: article for article in articles}

    query = {"shipping", "delivery", "times"}
    shipping_score = score_article(by_slug["shipping-times"], query)
    sizing_score = score_article(by_slug["sizing-and-fit"], query)

    assert shipping_score > sizing_score
    assert 0.0 <= shipping_score <= 1.0


def test_find_knowledge_match_threshold(client):
    with client.app.state.session_factory() as session:
        match = find_knowledge_match(session, "How long does shipping take?", 0.5)
        assert match is not None
        assert match.article.slug == "shipping-times"

        miss = find_knowledge_match(session, "totally unrelated question", 0.5)
        assert miss is None


def test_articles_api_lists_and_upserts(client, admin_headers):
    assert client.get("/articles").status_code == 401

    listing = client.get("/articles", headers=admin_headers)
    assert listing.status_code == 200
    assert any(item["slug"] == "shipping-times" for item in listing.json())

    created = client.put(
        "/articles/warranty-policy",
        json={
            "title": "Warranty policy",
            "body": "All products include a 12-month warranty.",
            "tags": "warranty guarantee",
            "active": True,
        },
        headers=admin_headers,
    )
    assert created.status_code == 200
    assert created.json()["slug"] == "warranty-policy"

    updated = client.put(
        "/articles/warranty-policy",
        json={"title": "Warranty policy", "body": "Updated text.", "tags": "", "active": False},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["body"] == "Updated text."
    assert updated.json()["active"] is False

    assert (
        client.put(
            "/articles/BAD SLUG",
            json={"title": "x", "body": "y"},
            headers=admin_headers,
        ).status_code
        == 422
    )
