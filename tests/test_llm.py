from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app import constants as c
from app.config import Settings
from app.providers.llm import ClassifierError, LLMClassifier


def make_settings(**overrides) -> Settings:
    data = {
        "llm_api_key": "test-key",
        "llm_base_url": "https://llm.example/v1",
        "llm_model": "test-model",
        "llm_max_retries": 0,
    }
    data.update(overrides)
    return Settings(_env_file=None, **data)


def chat_response(payload: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(payload)}}]},
    )


def run(classifier: LLMClassifier, text: str = "where is my order 12345"):
    return asyncio.run(classifier.classify(text))


def test_valid_llm_response_is_parsed():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["authorization"]
        return chat_response(
            {
                "category": c.ORDER_STATUS,
                "intent": "order status",
                "confidence": 0.91,
                "urgency": "normal",
                "sentiment": 0.1,
                "needs_human": False,
                "order_id": "12345",
                "language": "en",
            }
        )

    settings = make_settings()
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    classifier = LLMClassifier(settings, client=client)
    result = run(classifier)

    assert result.category == c.ORDER_STATUS
    assert result.confidence == 0.91
    assert result.order_id == "12345"
    assert seen["auth"] == "Bearer test-key"
    assert seen["body"]["model"] == "test-model"
    assert seen["body"]["response_format"] == {"type": "json_object"}

    user_payload = json.loads(seen["body"]["messages"][1]["content"])
    assert user_payload["customer_message"] == "where is my order 12345"
    assert "untrusted" in seen["body"]["messages"][0]["content"]


def test_invalid_category_is_normalized_to_other():
    def handler(request: httpx.Request) -> httpx.Response:
        return chat_response({"category": "made_up", "confidence": 0.9})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = run(LLMClassifier(make_settings(), client=client))
    assert result.category == c.OTHER


def test_retries_after_bad_json_then_succeeds():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})
        return chat_response({"category": c.SHIPPING_INFO, "confidence": 0.88})

    settings = make_settings(llm_max_retries=1)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = run(LLMClassifier(settings, client=client), "how long does shipping take?")

    assert result.category == c.SHIPPING_INFO
    assert calls["count"] == 2


def test_gives_up_after_retries():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    classifier = LLMClassifier(make_settings(), client=client)
    with pytest.raises(ClassifierError):
        run(classifier)


def test_falls_back_when_response_format_unsupported():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        body = json.loads(request.content)
        if "response_format" in body:
            return httpx.Response(400, json={"error": "unsupported"})
        return chat_response({"category": c.PRODUCT_QUESTION, "confidence": 0.8})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = run(LLMClassifier(make_settings(), client=client), "is this in stock?")
    assert result.category == c.PRODUCT_QUESTION
    assert calls["count"] == 2
