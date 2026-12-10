from __future__ import annotations

from dataclasses import dataclass

from app import constants as c
from app.core.classification import ClassificationResult


def detect_injection(text: str) -> bool:
    return any(pattern.search(text) for pattern in c.INJECTION_PATTERNS)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


@dataclass(frozen=True)
class Decision:
    auto_reply: bool
    reasons: tuple[str, ...]
    priority: str


def decide(
    text: str,
    classification: ClassificationResult,
    template,
    settings,
    previous_contacts: int = 0,
) -> Decision:
    """Apply deterministic safety rules on top of the classifier's suggestion.

    The classifier is allowed to be wrong; it is never allowed to decide that a
    reply may be sent. That decision lives here and is fully unit-testable.
    """

    reasons: list[str] = []

    if template is None or not template.active:
        reasons.append("no_active_template")
    elif not template.auto_send:
        reasons.append("template_auto_send_disabled")

    if classification.category not in c.AUTO_REPLY_CATEGORIES:
        reasons.append("category_requires_human")

    if classification.confidence < settings.confidence_threshold:
        reasons.append("low_confidence")

    if classification.urgency == "high":
        reasons.append("urgent_message")

    if classification.sentiment <= settings.negative_sentiment_threshold:
        reasons.append("negative_sentiment")

    if classification.needs_human:
        reasons.append("classifier_escalation")

    if detect_injection(text):
        reasons.append("prompt_injection_suspected")

    stripped = text.strip()
    if len(stripped) < 3:
        reasons.append("message_too_short")
    if len(text) > settings.max_message_chars:
        reasons.append("message_too_long")

    required_detail = c.REQUIRED_DETAILS.get(classification.category)
    if required_detail and not getattr(classification, required_detail, None):
        reasons.append(f"missing_{required_detail}")

    if previous_contacts >= settings.repeat_contact_limit:
        reasons.append("repeat_contact")

    reasons = _dedupe(reasons)

    high_priority = (
        classification.urgency == "high"
        or classification.category in c.HIGH_PRIORITY_CATEGORIES
        or "negative_sentiment" in reasons
    )
    priority = "high" if high_priority else "normal"

    return Decision(
        auto_reply=not reasons,
        reasons=tuple(reasons),
        priority=priority,
    )
