#!/usr/bin/env python3
"""Export agent corrections as an evaluation JSONL file.

Usage:
    python scripts/export_corrections.py --output evals/corrections.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.db import make_engine, make_session_factory  # noqa: E402
from app.services.corrections import export_correction_cases  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parents[1] / "evals" / "corrections.jsonl"),
    )
    args = parser.parse_args()

    settings = get_settings()
    engine = make_engine(settings.database_url)
    factory = make_session_factory(engine)

    with factory() as session:
        cases = export_correction_cases(session)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + ("\n" if cases else ""),
        encoding="utf-8",
    )
    print(f"wrote {len(cases)} cases to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
