from __future__ import annotations

import threading
from collections import Counter


class Metrics:
    """Tiny in-process Prometheus-style counter registry.

    Deliberately dependency-free. Counters reset on restart; durable numbers
    live in the database and are exposed as gauges by the /metrics endpoint.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: Counter[tuple[str, tuple[tuple[str, str], ...]]] = Counter()

    def inc(self, name: str, **labels: str) -> None:
        key = (name, tuple(sorted(labels.items())))
        with self._lock:
            self._counters[key] += 1

    def value(self, name: str, **labels: str) -> int:
        key = (name, tuple(sorted(labels.items())))
        with self._lock:
            return self._counters[key]

    def render(self) -> str:
        with self._lock:
            snapshot = sorted(self._counters.items())

        grouped: dict[str, list[tuple[tuple[tuple[str, str], ...], int]]] = {}
        for (name, labels), value in snapshot:
            grouped.setdefault(name, []).append((labels, value))

        lines: list[str] = []
        for name, samples in grouped.items():
            lines.append(f"# TYPE {name} counter")
            for labels, value in samples:
                label_text = ""
                if labels:
                    rendered = ",".join(f'{key}="{val}"' for key, val in labels)
                    label_text = f"{{{rendered}}}"
                lines.append(f"{name}{label_text} {value}")
        return "\n".join(lines)


metrics = Metrics()
