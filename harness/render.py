"""Terminal rendering: consumes events, never produces them."""

from __future__ import annotations

import sys
from typing import Any, TextIO

from rich.console import Console, Group
from rich.markup import escape
from rich.text import Text

from .config import RenderConfig

_PREFIX = {
    "reasoning": "◆",
    "tool_call": "⚡",
    "tool_result": "↳",
    "step_done": "▸",
    "error": "✗",
    "note": "·",
}


class Renderer:
    """Renders events to a terminal, degrading to plain lines when not a TTY."""

    def __init__(self, config: RenderConfig | None = None, stream: TextIO | None = None) -> None:
        self.config = config or RenderConfig()
        self.stream = stream or sys.stdout
        self.interactive = bool(getattr(self.stream, "isatty", lambda: False)())
        self.console = Console(
            file=self.stream,
            force_terminal=self.interactive and self.config.color,
            no_color=not self.config.color,
            highlight=False,
            emoji=False,
            soft_wrap=True,
            width=None if self.interactive else 120,
        )
        self._reasoning_buffer: list[str] = []
        self._header_shown = ""

    # ------------------------------------------------------------ public

    def agent_header(self, agent: str, detail: str = "") -> None:
        if self._header_shown == agent:
            return
        self._header_shown = agent
        label = Text("◆ ", style="cyan")
        label.append(agent, style="bold cyan")
        if detail:
            label.append(f"    {detail}", style="dim")
        self.console.print(label)

    def emit(self, event: dict[str, Any]) -> None:
        kind = event.get("type", "")
        handler = getattr(self, f"_on_{kind}", None)
        if handler is not None:
            handler(event)

    def flush(self) -> None:
        self._flush_reasoning()

    def close(self) -> None:
        self.flush()

    # ---------------------------------------------------------- handlers

    def _on_token(self, event: dict[str, Any]) -> None:
        text = str(event.get("text", ""))
        if not text:
            return
        self._flush_reasoning()
        self.console.print(escape(text), end="", soft_wrap=True, markup=False)

    def _on_reasoning(self, event: dict[str, Any]) -> None:
        text = str(event.get("text", "")).strip()
        if not text:
            return
        self._reasoning_buffer.append(text)
        self._header_shown = "" if not self.interactive else self._header_shown

    def _flush_reasoning(self) -> None:
        if not self._reasoning_buffer:
            return
        text = "\n".join(self._reasoning_buffer).strip()
        self._reasoning_buffer.clear()
        if not text:
            return
        lines = text.splitlines()
        limit = self.config.reasoning_lines
        if len(lines) > limit:
            head = lines[:limit]
            lines = head + [f"... 还有 {len(lines) - limit} 行思考"]
        for index, line in enumerate(lines):
            prefix = "  " if index else "◆ "
            self.console.print(
                Text(prefix, style="dim") + Text(line, style="grey50"), markup=False, soft_wrap=True
            )

    def _on_tool_call(self, event: dict[str, Any]) -> None:
        self._flush_reasoning()
        tool = str(event.get("tool", ""))
        step = event.get("step")
        args = event.get("args") or {}
        head = Text("  ⚡ ", style="yellow")
        head.append(tool, style="bold yellow")
        if step:
            head.append(f"  [step {step}]", style="dim")
        self.console.print(head)
        if self.config.show_args and args:
            body = _short_json(args)
            self.console.print(Text(f"     {body}", style="grey62"), markup=False, soft_wrap=True)

    def _on_tool_result(self, event: dict[str, Any]) -> None:
        ok = bool(event.get("ok"))
        ms = event.get("ms", 0)
        log = str(event.get("log", "")).strip()
        style = "green" if ok else "red"
        marker = "✓" if ok else "✗"
        head = Text("  ↳ ", style=style)
        head.append(f"{marker} {'完成' if ok else '失败'} {ms}ms", style=style)
        self.console.print(head)
        if log:
            first = log.splitlines()[0]
            self.console.print(Text(f"     {first[:200]}", style="grey62"), markup=False, soft_wrap=True)

    def _on_step_done(self, event: dict[str, Any]) -> None:
        step = event.get("step", "")
        progress = event.get("progress") or ""
        text = Text("▸ ", style="blue")
        text.append(f"步骤 {step} 完成", style="blue")
        if progress:
            text.append(f" · {progress}", style="dim")
        self.console.print(text)

    def _on_error(self, event: dict[str, Any]) -> None:
        self._flush_reasoning()
        message = str(event.get("message", "")).strip()
        self.console.print(Text("✗ ", style="red") + Text(message, style="red"), markup=False)

    def _on_note(self, event: dict[str, Any]) -> None:
        message = str(event.get("message", "")).strip()
        if message:
            self.console.print(Text(f"· {message}", style="cyan"), markup=False)

    # ------------------------------------------------------------ status

    def status(self, work_order: str, tokens: tuple[int, int], elapsed: str, steps: str) -> None:
        line = (
            f"  {work_order} · tokens {tokens[0]}/{tokens[1]} · {elapsed} · {steps}"
        )
        self.console.print(Text("─" * min(self.console.width, 60), style="grey30"))
        self.console.print(Text(line, style="grey58"), markup=False)


def _short_json(payload: dict[str, Any], limit: int = 160) -> str:
    import json

    try:
        text = json.dumps(payload, ensure_ascii=False)
    except (TypeError, ValueError):
        text = str(payload)
    return text if len(text) <= limit else text[:limit] + "…"


class NullRenderer(Renderer):
    """Consumes events without printing; used by tests and headless runs."""

    def __init__(self, config: RenderConfig | None = None) -> None:
        import io

        super().__init__(config, stream=io.StringIO())


def summarise_group(events: list[dict[str, Any]]) -> Group:
    """Group events for a single display block (used by the REPL)."""
    from rich.text import Text as _Text

    return Group(*[_Text(str(e)) for e in events])
