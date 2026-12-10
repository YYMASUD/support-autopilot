#!/usr/bin/env python3
"""Evaluate classification and auto-reply safety against the golden dataset.

Usage:
    python scripts/evaluate.py
    python scripts/evaluate.py --provider openai --min-precision 0.95
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.providers import build_classifier  # noqa: E402
from app.services.evaluation import (  # noqa: E402
    compute_metrics,
    evaluate_cases,
    load_cases,
    misclassifications,
    unsafe_auto_replies,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--file",
        default=str(Path(__file__).resolve().parents[1] / "evals" / "golden.jsonl"),
        help="JSONL golden dataset",
    )
    parser.add_argument("--provider", choices=["heuristic", "openai"], default=None)
    parser.add_argument("--min-precision", type=float, default=0.95)
    parser.add_argument("--min-category-accuracy", type=float, default=0.0)
    parser.add_argument("--json", action="store_true", help="print metrics as JSON")
    parser.add_argument("--show", type=int, default=10, help="misclassifications to show")
    args = parser.parse_args()

    settings = get_settings()
    if args.provider:
        settings = settings.model_copy(update={"provider": args.provider})

    cases = load_cases(args.file)
    classifier = build_classifier(settings)
    rows = asyncio.run(evaluate_cases(cases, classifier, settings))
    metrics = compute_metrics(rows)

    if args.json:
        print(json.dumps(metrics, indent=2))
    else:
        print(f"dataset          : {args.file}")
        print(f"provider         : {classifier.name}")
        print(f"cases            : {metrics['total']}")
        print(f"category accuracy: {metrics['category_accuracy']:.1%}")
        print(f"auto-reply precision: {metrics['auto_reply_precision']:.1%}")
        print(f"auto-reply recall   : {metrics['auto_reply_recall']:.1%}")
        print(f"false auto-reply rate: {metrics['false_auto_reply_rate']:.1%}")
        print(
            "confusion        : "
            f"TP={metrics['true_positive']} FP={metrics['false_positive']} "
            f"FN={metrics['false_negative']} TN={metrics['true_negative']}"
        )

        wrong = misclassifications(rows, args.show)
        if wrong:
            print("\nMisclassified examples:")
            for row in wrong:
                print(
                    f"  - expected {row.case.expected_category!r}, "
                    f"got {row.predicted_category!r} "
                    f"(confidence {row.confidence:.2f}): {row.case.text}"
                )

        unsafe = unsafe_auto_replies(rows)
        if unsafe:
            print("\nUnsafe auto-replies:")
            for row in unsafe:
                print(f"  - {row.case.text}  reasons={row.reasons}")

    failed = False
    if metrics["auto_reply_precision"] < args.min_precision:
        print(
            f"\nFAIL: auto-reply precision {metrics['auto_reply_precision']:.1%} "
            f"is below {args.min_precision:.1%}",
            file=sys.stderr,
        )
        failed = True
    if metrics["category_accuracy"] < args.min_category_accuracy:
        print(
            f"\nFAIL: category accuracy {metrics['category_accuracy']:.1%} "
            f"is below {args.min_category_accuracy:.1%}",
            file=sys.stderr,
        )
        failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
