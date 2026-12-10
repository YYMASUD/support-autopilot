from __future__ import annotations

import re
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field, field_validator

from app import constants as c

# Keyword sets are intentionally simple and explainable. They are a fast, offline
# fallback and a safety net - never the only classifier in production.
CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    c.ORDER_STATUS: (
        "where is my order",
        "where's my order",
        "order status",
        "track my order",
        "tracking number",
        "tracking link",
        "hasn't arrived",
        "has not arrived",
        "not arrived",
        "still waiting",
        "delivery status",
        "when will my order",
        "order hasn't",
    ),
    c.SHIPPING_INFO: (
        "shipping",
        "delivery time",
        "delivery times",
        "how long does delivery",
        "how long does shipping",
        "how long will delivery",
        "ship to",
        "international shipping",
        "postage",
        "dispatch",
        "courier",
        "delivery options",
    ),
    c.RETURNS_REFUNDS: (
        "refund",
        "return",
        "returns",
        "exchange",
        "send it back",
        "send back",
        "money back",
        "warranty",
        "damaged",
        "defective",
        "replacement",
    ),
    c.BILLING_PAYMENT: (
        "charged",
        "charge",
        "invoice",
        "billing",
        "payment",
        "credit card",
        "paypal",
        "subscription",
        "double charged",
        "receipt",
        "transaction",
        "overcharged",
    ),
    c.ACCOUNT_ACCESS: (
        "log in",
        "login",
        "sign in",
        "password",
        "reset my",
        "can't access",
        "cannot access",
        "account locked",
        "verification code",
        "two factor",
        "2fa",
        "account access",
    ),
    c.COMPLAINT: (
        "complaint",
        "terrible",
        "awful",
        "worst",
        "angry",
        "furious",
        "unacceptable",
        "scam",
        "disappointed",
        "ridiculous",
        "appalling",
        "never again",
        "poor service",
        "bad service",
    ),
    c.PRODUCT_QUESTION: (
        "do you have",
        "do you sell",
        "in stock",
        "out of stock",
        "color",
        "colour",
        "size",
        "material",
        "compatible",
        "specification",
        "specs",
        "available in",
        "restock",
        "dimensions",
        "ingredients",
    ),
}

CATEGORY_PRIORITY = (
    c.BILLING_PAYMENT,
    c.RETURNS_REFUNDS,
    c.ACCOUNT_ACCESS,
    c.COMPLAINT,
    c.ORDER_STATUS,
    c.SHIPPING_INFO,
    c.PRODUCT_QUESTION,
)

_URGENCY_RE = tuple(re.compile(rf"\b{re.escape(word)}\b", re.I) for word in c.URGENCY_KEYWORDS)

_HUMAN_REQUEST_RE = tuple(
    re.compile(rf"\b{re.escape(phrase)}\b", re.I)
    for phrase in (
        "speak to a human",
        "talk to a human",
        "real person",
        "human agent",
        "speak to a person",
        "talk to someone",
        "speak to your manager",
        "talk to a manager",
    )
)

_SENTIMENT_LEXICON: dict[str, float] = {
    "awful": -0.8,
    "terrible": -0.8,
    "worst": -0.9,
    "horrible": -0.8,
    "angry": -0.7,
    "furious": -0.9,
    "unacceptable": -0.8,
    "scam": -1.0,
    "disappointed": -0.5,
    "ridiculous": -0.6,
    "hate": -0.8,
    "never again": -0.8,
    "broken": -0.4,
    "damaged": -0.4,
    "frustrated": -0.6,
    "upset": -0.6,
    "not happy": -0.7,
    "delayed": -0.3,
    "late": -0.3,
    "thanks": 0.4,
    "thank you": 0.5,
    "great": 0.5,
    "love": 0.7,
    "perfect": 0.6,
    "excellent": 0.7,
}

_compiled_keywords: dict[str, tuple[re.Pattern[str], ...]] = {
    category: tuple(re.compile(rf"\b{re.escape(word)}\b", re.I) for word in words)
    for category, words in CATEGORY_KEYWORDS.items()
}


class ClassificationResult(BaseModel):
    """Structured output shared by every classifier implementation."""

    category: str = c.OTHER
    intent: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    urgency: str = "normal"
    sentiment: float = Field(default=0.0, ge=-1.0, le=1.0)
    needs_human: bool = False
    needs_human_reason: str | None = None
    order_id: str | None = None
    language: str = "en"

    @field_validator("category")
    @classmethod
    def _known_category(cls, value: str) -> str:
        return value if value in c.CATEGORIES else c.OTHER

    @field_validator("urgency")
    @classmethod
    def _known_urgency(cls, value: str) -> str:
        return value if value in {"low", "normal", "high"} else "normal"


@runtime_checkable
class Classifier(Protocol):
    name: str

    async def classify(
        self, text: str, context: dict[str, Any] | None = None
    ) -> ClassificationResult: ...


def parse_classification(payload: dict[str, Any]) -> ClassificationResult:
    """Validate a raw provider payload, ignoring unknown keys and coercing numbers."""

    if not isinstance(payload, dict):
        raise ValueError("classification payload must be an object")

    allowed = set(ClassificationResult.model_fields)
    data = {key: value for key, value in payload.items() if key in allowed}

    if "category" not in data or "confidence" not in data:
        raise ValueError("classification payload must include category and confidence")

    for key in ("confidence", "sentiment"):
        if key in data and isinstance(data[key], str):
            try:
                data[key] = float(data[key])
            except ValueError as exc:  # pragma: no cover - defensive
                raise ValueError(f"{key} must be numeric") from exc

    if "needs_human" in data and isinstance(data["needs_human"], str):
        data["needs_human"] = data["needs_human"].strip().lower() in {"1", "true", "yes"}

    return ClassificationResult(**data)


def find_order_id(text: str) -> str | None:
    for pattern in c.ORDER_ID_PATTERNS:
        for match in pattern.finditer(text):
            candidate = match.group(1).strip().upper()
            # Order IDs contain digits; this rejects "order status" / "order number is missing".
            if any(character.isdigit() for character in candidate):
                return candidate
    return None


def detect_urgency(text: str) -> bool:
    return any(pattern.search(text) for pattern in _URGENCY_RE)


def score_sentiment(text: str) -> float:
    score = 0.0
    for phrase, weight in _SENTIMENT_LEXICON.items():
        if re.search(rf"\b{re.escape(phrase)}\b", text, re.I):
            score += weight
    return max(-1.0, min(1.0, round(score, 2)))


def requested_human(text: str) -> bool:
    return any(pattern.search(text) for pattern in _HUMAN_REQUEST_RE)


_LANGUAGE_STOPWORDS: dict[str, set[str]] = {
    "en": {
        "the",
        "and",
        "you",
        "your",
        "with",
        "have",
        "has",
        "this",
        "that",
        "from",
        "about",
        "please",
        "hello",
        "thanks",
        "order",
        "shipping",
        "where",
        "what",
        "when",
        "how",
        "does",
        "need",
        "want",
        "can",
    },
    "es": {
        "el",
        "la",
        "los",
        "las",
        "un",
        "una",
        "de",
        "del",
        "que",
        "por",
        "para",
        "con",
        "hola",
        "gracias",
        "pedido",
        "envío",
        "envio",
        "cuánto",
        "cuanto",
        "tarda",
        "dónde",
        "donde",
        "mi",
        "tu",
        "es",
        "está",
        "esta",
        "quiero",
        "necesito",
        "ayuda",
        "días",
        "dias",
    },
    "de": {
        "der",
        "die",
        "das",
        "und",
        "ist",
        "nicht",
        "mit",
        "für",
        "fur",
        "von",
        "zu",
        "den",
        "dem",
        "ein",
        "eine",
        "hallo",
        "danke",
        "bestellung",
        "versand",
        "wie",
        "lange",
        "dauert",
        "wo",
        "meine",
        "mein",
        "ich",
        "brauche",
        "hilfe",
        "tage",
    },
    "fr": {
        "le",
        "la",
        "les",
        "un",
        "une",
        "de",
        "du",
        "des",
        "et",
        "est",
        "pour",
        "avec",
        "bonjour",
        "merci",
        "commande",
        "livraison",
        "combien",
        "temps",
        "où",
        "ou",
        "je",
        "mon",
        "ma",
        "besoin",
        "aide",
        "jours",
    },
}

_LANGUAGE_TOKEN_RE = re.compile(r"[a-zà-ÿß]+", re.IGNORECASE)


def detect_language(text: str) -> str:
    tokens = set(_LANGUAGE_TOKEN_RE.findall((text or "").lower()))
    scores = {
        language: len(tokens & stopwords) for language, stopwords in _LANGUAGE_STOPWORDS.items()
    }
    best_language, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score >= 2:
        return best_language
    return "en"


class HeuristicClassifier:
    """Deterministic keyword classifier. No network, no API key, fully testable."""

    name = "heuristic"

    async def classify(
        self, text: str, context: dict[str, Any] | None = None
    ) -> ClassificationResult:
        scores = {
            category: sum(1 for pattern in patterns if pattern.search(text))
            for category, patterns in _compiled_keywords.items()
        }

        best_category = c.OTHER
        best_score = 0
        for category in CATEGORY_PRIORITY:
            if scores[category] > best_score:
                best_category = category
                best_score = scores[category]

        order_id = find_order_id(text)
        if best_score == 0:
            confidence = 0.2
        elif best_score == 1:
            confidence = 0.62
        elif best_score == 2:
            confidence = 0.8
        elif best_score == 3:
            confidence = 0.88
        else:
            confidence = 0.93

        if best_category == c.ORDER_STATUS and order_id:
            confidence = min(0.95, confidence + 0.04)

        urgency = "high" if detect_urgency(text) else "normal"
        sentiment = score_sentiment(text)
        wants_human = requested_human(text)

        return ClassificationResult(
            category=best_category,
            intent=best_category.replace("_", " "),
            confidence=round(confidence, 2),
            urgency=urgency,
            sentiment=sentiment,
            needs_human=wants_human or urgency == "high" or sentiment <= -0.5,
            needs_human_reason=(
                "customer_requested_human"
                if wants_human
                else "urgent_language"
                if urgency == "high"
                else "negative_sentiment"
                if sentiment <= -0.5
                else None
            ),
            order_id=order_id,
            language=detect_language(text),
        )


def available_categories() -> tuple[str, ...]:
    return c.CATEGORIES
