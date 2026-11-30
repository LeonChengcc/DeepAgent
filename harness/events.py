"""Event construction, sequencing and JSONL persistence."""

from __future__ import annotations

import io
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

TYPES = ("token", "reasoning", "tool_call", "tool_result", "step_done", "error", "note")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


class EventBus:
    """Produces numbered events; optionally mirrors them to a JSONL sink."""

    def __init__(self, sink: Path | None = None, agent: str = "-") -> None:
        self._seq = 0
        self.agent = agent
        self._stream: io.TextIOBase | None = None
        if sink is not None:
            sink.parent.mkdir(parents=True, exist_ok=True)
            self._stream = sink.open("a", encoding="utf-8", newline="\n")

    @property
    def seq(self) -> int:
        return self._seq

    def emit(self, type_: str, agent: str | None = None, **payload: Any) -> dict[str, Any]:
        if type_ not in TYPES:
            raise ValueError(f"unknown event type '{type_}'")
        self._seq += 1
        event = {
            "seq": self._seq,
            "ts": _now(),
            "type": type_,
            "agent": agent or self.agent,
            **payload,
        }
        if self._stream is not None:
            self._stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            self._stream.flush()
        return event

    def close(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None

    def __enter__(self) -> "EventBus":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def read_events(path: Path) -> Iterator[dict[str, Any]]:
    """Replay a JSONL event file, skipping malformed lines."""
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def write_events(path: Path, events: Iterable[dict[str, Any]]) -> None:
    from .events import _now as now  # local import keeps the public surface small

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        for item in events:
            handle.write(json.dumps({"ts": now(), **item}, ensure_ascii=False) + "\n")


def is_tty(stream: object | None = None) -> bool:
    stream = stream or sys.stdout
    return bool(getattr(stream, "isatty", lambda: False)())
