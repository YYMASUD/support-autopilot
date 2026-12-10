from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.config import Settings
from app.core.classification import HeuristicClassifier
from app.services.evaluation import (
    EvaluationRow,
    GoldenCase,
    compute_metrics,
    evaluate_cases,
    load_cases,
    misclassifications,
    unsafe_auto_replies,
)

DATASET = Path(__file__).resolve().parents[1] / "evals" / "golden.jsonl"


def row(category: str, auto: bool, expected_category: str, expected_auto: bool):
    return EvaluationRow(
        case=GoldenCase("sample", expected_category, expected_auto),
        predicted_category=category,
        confidence=0.9,
        predicted_auto_reply=auto,
        reasons=(),
    )


def test_golden_dataset_is_valid():
    cases = load_cases(DATASET)
    assert len(cases) >= 60
    assert all(case.text for case in cases)
    assert len({case.text for case in cases}) == len(cases)


def test_load_rejects_unknown_category(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text(
        '{"text": "hello there", "expected_category": "nope", "expected_auto_reply": false}\n'
    )
    with pytest.raises(ValueError, match="unknown category"):
        load_cases(path)


def test_metric_math():
    rows = [
        row("order_status", True, "order_status", True),  # TP
        row("order_status", False, "order_status", True),  # FN
        row("other", True, "other", False),  # FP
        row("other", False, "other", False),  # TN
        row("complaint", False, "complaint", False),  # TN
    ]
    metrics = compute_metrics(rows)

    assert metrics["total"] == 5
    assert metrics["true_positive"] == 1
    assert metrics["false_positive"] == 1
    assert metrics["false_negative"] == 1
    assert metrics["true_negative"] == 2
    assert metrics["auto_reply_precision"] == 0.5
    assert metrics["auto_reply_recall"] == 0.5
    assert metrics["false_auto_reply_rate"] == pytest.approx(1 / 3, abs=0.0001)
    assert metrics["category_accuracy"] == 1.0


def test_metric_edge_cases():
    with pytest.raises(ValueError):
        compute_metrics([])

    metrics = compute_metrics([row("other", False, "other", False)])
    assert metrics["auto_reply_precision"] == 1.0
    assert metrics["auto_reply_recall"] == 1.0
    assert metrics["false_auto_reply_rate"] == 0.0


def test_unlabeled_cases_only_affect_category_accuracy():
    unlabeled = EvaluationRow(
        case=GoldenCase("sample", "order_status", None),
        predicted_category="shipping_info",
        confidence=0.9,
        predicted_auto_reply=True,
        reasons=(),
    )
    labeled = row("order_status", True, "order_status", True)
    metrics = compute_metrics([unlabeled, labeled])

    assert metrics["total"] == 2
    assert metrics["auto_labeled"] == 1
    assert metrics["category_accuracy"] == 0.5
    assert metrics["auto_reply_precision"] == 1.0
    assert metrics["auto_reply_recall"] == 1.0
    assert metrics["true_positive"] == 1


def test_heuristic_classifier_meets_safety_baseline():
    settings = Settings(_env_file=None, provider="heuristic", log_level="ERROR")
    cases = load_cases(DATASET)
    rows = asyncio.run(evaluate_cases(cases, HeuristicClassifier(), settings))
    metrics = compute_metrics(rows)

    assert metrics["auto_reply_precision"] >= 0.95, unsafe_auto_replies(rows)
    assert metrics["auto_reply_recall"] >= 0.8, metrics
    assert metrics["category_accuracy"] >= 0.85, misclassifications(rows)


def test_misclassification_helpers_are_filtered():
    rows = [
        row("order_status", True, "order_status", True),
        row("other", True, "order_status", False),
        row("other", False, "complaint", False),
    ]
    assert len(misclassifications(rows)) == 2
    assert len(unsafe_auto_replies(rows)) == 1
