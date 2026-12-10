from __future__ import annotations

import re
from collections.abc import Mapping

_PLACEHOLDER_RE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}")


class MissingTemplateData(Exception):
    def __init__(self, missing: set[str]):
        self.missing = missing
        super().__init__(f"missing template data: {', '.join(sorted(missing))}")


def placeholders_in(template: str) -> set[str]:
    return set(_PLACEHOLDER_RE.findall(template or ""))


def render(template: str, context: Mapping[str, str]) -> str:
    """Fill {{placeholders}}. Missing or empty values raise instead of guessing."""

    missing = {
        name for name in placeholders_in(template) if not str(context.get(name, "") or "").strip()
    }
    if missing:
        raise MissingTemplateData(missing)

    def replace(match: re.Match[str]) -> str:
        return str(context[match.group(1)]).strip()

    rendered = _PLACEHOLDER_RE.sub(replace, template)
    return re.sub(r"\n{3,}", "\n\n", rendered).strip()
