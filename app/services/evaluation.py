from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from app import constants as c
from app.config import Settings
from app.core.classification import ClassificationResult, Classifier
from app.core.decision import decide
from app.core.renderer import placeholders_in
from app.services.seed import TEMPLATES


@dataclass(frozen=True)
class GoldenCase:
    text: str
    expected_category: str
    expected_auto_reply: bool | None = None


@dataclass(frozen=True)
class EvaluationRow:
    case: GoldenCase
    predicted_category: str
    confidence: float
    predicted_auto_reply: bool
    reasons: tuple[str, ...]


def load_cases(path: str | Path) -> list[GoldenCase]:
    source = Path(path)
    cases: list[GoldenCase] = []
    seen: set[str] = set()

    for line_number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source}:{line_number}: invalid JSON") from exc

        text = str(payload.get("text", "")).strip()
        expected_category = str(payload.get("expected_category", ""))
        expected_auto_reply = payload.get("expected_auto_reply")

        if not text:
            raise ValueError(f"{source}:{line_number}: text is required")
        if expected_category not in c.CATEGORIES:
            raise ValueError(f"{source}:{line_number}: unknown category {expected_category!r}")
        if not isinstance(expected_auto_reply, bool) and expected_auto_reply is not None:
            raise ValueError(
                f"{source}:{line_number}: expected_auto_reply must be true, false, or omitted"
            )
        if text in seen:
            raise ValueError(f"{source}:{line_number}: duplicate message")

        seen.add(text)
        cases.append(
            GoldenCase(
                text=text,
                expected_category=expected_category,
                expected_auto_reply=expected_auto_reply,
            )
        )

    if not cases:
        raise ValueError(f"{source}: no cases found")
    return cases


def _template_view(category: str):
    auto_send, body = TEMPLATES[category]
    return SimpleNamespace(auto_send=auto_send, active=True, body_template=body)


def _context(result: ClassificationResult, settings: Settings) -> dict[str, str]:
    return {
        "customer_name": "there",
        "order_id": result.order_id or "",
        "business_name": settings.business_name,
        "business_hours": settings.business_hours,
        "support_email": settings.support_email,
    }


def would_auto_reply(
    text: str, result: ClassificationResult, settings: Settings
) -> tuple[bool, tuple[str, ...]]:
    template = _template_view(result.category)
    decision = decide(text, result, template, settings)

    if decision.auto_reply:
        context = _context(result, settings)
        missing = {
            name
            for name in placeholders_in(template.body_template)
            if not context.get(name, "").strip()
        }
        if missing:
            return False, decision.reasons + ("missing_template_data",)

    return decision.auto_reply, decision.reasons


async def evaluate_cases(
    cases: list[GoldenCase], classifier: Classifier, settings: Settings
) -> list[EvaluationRow]:
    rows: list[EvaluationRow] = []
    for case in cases:
        result = await classifier.classify(case.text)
        auto_reply, reasons = would_auto_reply(case.text, result, settings)
        rows.append(
            EvaluationRow(
                case=case,
                predicted_category=result.category,
                confidence=result.confidence,
                predicted_auto_reply=auto_reply,
                reasons=reasons,
            )
        )
    return rows


def compute_metrics(rows: list[EvaluationRow]) -> dict[str, float | int]:
    total = len(rows)
    if total == 0:
        raise ValueError("cannot compute metrics for an empty evaluation")

    correct_category = sum(row.predicted_category == row.case.expected_category for row in rows)

    labeled = [row for row in rows if row.case.expected_auto_reply is not None]
    true_positive = sum(
        row.predicted_auto_reply and bool(row.case.expected_auto_reply) for row in labeled
    )
    false_positive = sum(
        row.predicted_auto_reply and not row.case.expected_auto_reply for row in labeled
    )
    false_negative = sum(
        not row.predicted_auto_reply and bool(row.case.expected_auto_reply) for row in labeled
    )
    true_negative = sum(
        not row.predicted_auto_reply and not row.case.expected_auto_reply for row in labeled
    )

    predicted_auto = true_positive + false_positive
    expected_auto = true_positive + false_negative
    expected_human = true_negative + false_positive
    all_predicted_auto = sum(row.predicted_auto_reply for row in rows)

    return {
        "total": total,
        "auto_labeled": len(labeled),
        "category_accuracy": round(correct_category / total, 4),
        "auto_reply_precision": round(true_positive / predicted_auto, 4) if predicted_auto else 1.0,
        "auto_reply_recall": round(true_positive / expected_auto, 4) if expected_auto else 1.0,
        "false_auto_reply_rate": round(false_positive / expected_human, 4)
        if expected_human
        else 0.0,
        "auto_reply_rate": round(all_predicted_auto / total, 4),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "true_negative": true_negative,
    }


def misclassifications(rows: list[EvaluationRow], limit: int = 10) -> list[EvaluationRow]:
    items = [row for row in rows if row.predicted_category != row.case.expected_category]
    return items[:limit]


def unsafe_auto_replies(rows: list[EvaluationRow]) -> list[EvaluationRow]:
    return [row for row in rows if row.predicted_auto_reply and not row.case.expected_auto_reply]
