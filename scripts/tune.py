#!/usr/bin/env python3
"""Sweep confidence thresholds over labeled data and recommend a setting.

Usage:
    python scripts/tune.py
    python scripts/tune.py --extra evals/corrections.jsonl --min-precision 0.98
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.providers import build_classifier  # noqa: E402
from app.services.evaluation import load_cases  # noqa: E402
from app.services.tuning import choose_threshold, sweep_thresholds  # noqa: E402


async def run(args) -> int:
    settings = get_settings()
    if args.provider:
        settings = settings.model_copy(update={"provider": args.provider})

    cases = load_cases(args.file)
    seen = {case.text for case in cases}
    for extra in args.extra:
        for case in load_cases(extra):
            if case.text not in seen:
                seen.add(case.text)
                cases.append(case)

    classifier = build_classifier(settings)
    predictions = []
    for case in cases:
        predictions.append((case, await classifier.classify(case.text)))

    results = sweep_thresholds(predictions, settings)
    chosen = choose_threshold(results, args.min_precision)

    print(f"cases: {len(cases)}")
    print("threshold  precision  recall  auto-rate  false-auto  category")
    for result in results:
        marker = " *" if result["threshold"] == chosen["threshold"] else ""
        print(
            f"{result['threshold']:>8.2f}  "
            f"{result['auto_reply_precision']:>9.1%}  "
            f"{result['auto_reply_recall']:>6.1%}  "
            f"{result['auto_reply_rate']:>9.1%}  "
            f"{result['false_auto_reply_rate']:>10.1%}  "
            f"{result['category_accuracy']:>8.1%}{marker}"
        )

    print(
        f"\nrecommended: CONFIDENCE_THRESHOLD={chosen['threshold']:.2f} "
        f"(precision {chosen['auto_reply_precision']:.1%}, "
        f"recall {chosen['auto_reply_recall']:.1%})"
    )

    if chosen["auto_reply_precision"] < args.min_precision:
        print(
            f"warning: no threshold reached {args.min_precision:.0%} precision",
            file=sys.stderr,
        )
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--file",
        default=str(Path(__file__).resolve().parents[1] / "evals" / "golden.jsonl"),
    )
    parser.add_argument(
        "--extra",
        action="append",
        default=[],
        help="Additional golden/corrections JSONL (repeatable)",
    )
    parser.add_argument("--provider", choices=["heuristic", "openai"], default=None)
    parser.add_argument("--min-precision", type=float, default=0.98)
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
