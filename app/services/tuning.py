from __future__ import annotations

from app.config import Settings
from app.core.classification import ClassificationResult
from app.services.evaluation import (
    EvaluationRow,
    GoldenCase,
    compute_metrics,
    would_auto_reply,
)

DEFAULT_THRESHOLDS = tuple(round(0.5 + index * 0.05, 2) for index in range(10))


def sweep_thresholds(
    predictions: list[tuple[GoldenCase, ClassificationResult]],
    base_settings: Settings,
    thresholds=DEFAULT_THRESHOLDS,
) -> list[dict]:
    results: list[dict] = []
    for threshold in thresholds:
        settings = base_settings.model_copy(update={"confidence_threshold": threshold})
        rows: list[EvaluationRow] = []
        for case, classification in predictions:
            auto_reply, reasons = would_auto_reply(case.text, classification, settings)
            rows.append(
                EvaluationRow(
                    case=case,
                    predicted_category=classification.category,
                    confidence=classification.confidence,
                    predicted_auto_reply=auto_reply,
                    reasons=reasons,
                )
            )
        metrics = compute_metrics(rows)
        results.append({"threshold": threshold, **metrics})
    return results


def choose_threshold(results: list[dict], min_precision: float) -> dict:
    eligible = [
        result
        for result in results
        if result["auto_reply_precision"] >= min_precision and result["auto_labeled"] > 0
    ]
    if eligible:
        return max(
            eligible,
            key=lambda result: (
                result["auto_reply_recall"],
                result["auto_reply_rate"],
                result["threshold"],
            ),
        )
    return max(
        results,
        key=lambda result: (result["auto_reply_precision"], result["threshold"]),
    )
