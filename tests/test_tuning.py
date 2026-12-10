from __future__ import annotations

from app.core.classification import ClassificationResult
from app.services.evaluation import GoldenCase
from app.services.tuning import choose_threshold, sweep_thresholds


def metric(threshold, precision, recall, rate=0.5, labeled=10):
    return {
        "threshold": threshold,
        "auto_reply_precision": precision,
        "auto_reply_recall": recall,
        "auto_reply_rate": rate,
        "false_auto_reply_rate": 0.0,
        "category_accuracy": 0.9,
        "auto_labeled": labeled,
    }


def test_choose_threshold_prefers_recall_under_precision_floor():
    results = [
        metric(0.6, 0.99, 0.55, 0.5),
        metric(0.7, 0.98, 0.75, 0.4),
        metric(0.8, 0.90, 0.90, 0.3),
    ]
    chosen = choose_threshold(results, min_precision=0.98)
    assert chosen["threshold"] == 0.7


def test_choose_threshold_falls_back_to_best_precision():
    results = [
        metric(0.6, 0.90, 0.9),
        metric(0.7, 0.95, 0.7),
    ]
    chosen = choose_threshold(results, min_precision=0.99)
    assert chosen["threshold"] == 0.7


def test_sweep_thresholds_changes_coverage():
    case = GoldenCase("where is my order 12345", "order_status", expected_auto_reply=True)
    classification = ClassificationResult(category="order_status", confidence=0.8, order_id="12345")
    results = sweep_thresholds([(case, classification)], _settings(), thresholds=(0.5, 0.9))
    assert results[0]["auto_labeled"] == 1
    assert results[0]["auto_reply_rate"] == 1.0
    assert results[1]["auto_reply_rate"] == 0.0


def _settings():
    from app.config import Settings

    return Settings(_env_file=None)
