from __future__ import annotations

import asyncio

import pytest

from app import constants as c
from app.core.classification import (
    HeuristicClassifier,
    detect_language,
    find_order_id,
)


@pytest.fixture
def classifier() -> HeuristicClassifier:
    return HeuristicClassifier()


def classify(classifier: HeuristicClassifier, text: str):
    return asyncio.run(classifier.classify(text))


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("Where is my order? It still hasn't arrived.", c.ORDER_STATUS),
        ("How long does shipping take to Germany?", c.SHIPPING_INFO),
        ("I want a refund for this broken item", c.RETURNS_REFUNDS),
        ("I was charged twice on my credit card", c.BILLING_PAYMENT),
        ("I cannot log in and my password reset is not working", c.ACCOUNT_ACCESS),
        ("This is the worst service I have ever had", c.COMPLAINT),
        ("Do you have this in a blue colour and size M?", c.PRODUCT_QUESTION),
        ("Hello, I have a general question", c.OTHER),
    ],
)
def test_categories(classifier, text, category):
    assert classify(classifier, text).category == category


def test_order_confidence_and_id(classifier):
    result = classify(
        classifier,
        "Hi, where is my order? It still hasn't arrived. My order number is 12345.",
    )
    assert result.category == c.ORDER_STATUS
    assert result.order_id == "12345"
    assert result.confidence >= 0.75


def test_order_id_extraction_variants():
    assert find_order_id("order #A-9912 is late") == "A-9912"
    assert find_order_id("Order ID: 778899") == "778899"
    assert find_order_id("my order status please") is None
    assert find_order_id("reference ORD-445566") == "ORD-445566"


def test_urgent_messages_are_flagged(classifier):
    result = classify(classifier, "Where is my order 12345? This is urgent, I need it ASAP.")
    assert result.urgency == "high"
    assert result.needs_human is True


def test_negative_sentiment(classifier):
    result = classify(classifier, "This is terrible and unacceptable, I am furious.")
    assert result.sentiment <= -0.5
    assert result.needs_human is True


def test_human_request(classifier):
    result = classify(classifier, "I want to speak to a human about my invoice from yesterday.")
    assert result.needs_human is True
    assert result.needs_human_reason == "customer_requested_human"


def test_ambiguous_message_has_low_confidence(classifier):
    result = classify(classifier, "hello there")
    assert result.category == c.OTHER
    assert result.confidence < 0.75


def test_language_detection():
    assert detect_language("Hola, ¿cuánto tarda el envío a Alemania?") == "es"
    assert detect_language("Wie lange dauert der Versand nach Deutschland?") == "de"
    assert detect_language("Bonjour, combien de temps prend la livraison ?") == "fr"
    assert detect_language("Where is my order? It has not arrived.") == "en"
