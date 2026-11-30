"""Translate LangGraph async stream payloads into harness events."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable

from langchain_core.messages import AIMessageChunk, ToolMessage

EventFn = Callable[[str, str, dict[str, Any]], None]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    started: float = field(default_factory=time.monotonic)

    def add(self, metadata: dict[str, Any] | None) -> None:
        if not metadata:
            return
        self.input_tokens += int(metadata.get("input_tokens", 0) or 0)
        self.output_tokens += int(metadata.get("output_tokens", 0) or 0)

    @property
    def elapsed(self) -> str:
        seconds = int(time.monotonic() - self.started)
        return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def _text_of(message: Any) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return str(content or "")


def _reasoning_of(message: Any) -> str:
    additional = getattr(message, "additional_kwargs", None) or {}
    reasoning = additional.get("reasoning_content")
    if isinstance(reasoning, str) and reasoning.strip():
        return reasoning
    content = getattr(message, "content", None)
    if isinstance(content, list):
        parts = [
            str(block.get("text", ""))
            for block in content
            if isinstance(block, dict) and block.get("type") in {"reasoning", "thinking"}
        ]
        return "".join(parts)
    return ""


def _tool_calls_of(message: Any) -> list[dict[str, Any]]:
    calls = getattr(message, "tool_calls", None) or []
    return [call for call in calls if isinstance(call, dict)]


class StreamTranslator:
    """Owns per-run state so tokens, reasoning and builtin tool calls are emitted once."""

    def __init__(self, agent: str, emit: EventFn) -> None:
        self.agent = agent
        self.emit = emit
        self.usage = Usage()
        self._seen_calls: set[str] = set()
        self._seen_tools: set[str] = set()
        self.last_text = ""

    async def consume(self, stream: AsyncIterator[Any]) -> None:
        async for item in stream:
            self._handle(item)

    def _handle(self, item: Any) -> None:
        if not isinstance(item, tuple):
            return
        if len(item) == 3:
            _namespace, mode, payload = item
        elif len(item) == 2:
            mode, payload = item
        else:
            return
        if mode == "messages":
            self._on_messages(payload)
        elif mode == "updates":
            self._on_updates(payload)
        elif mode == "values" and isinstance(payload, dict):
            self.usage.add(_usage_from_state(payload))

    # ---------------------------------------------------------- handlers

    def _on_messages(self, payload: Any) -> None:
        if not isinstance(payload, tuple) or len(payload) < 2:
            return
        chunk, metadata = payload[0], payload[1]
        if not isinstance(chunk, AIMessageChunk):
            return
        reasoning = _reasoning_of(chunk)
        if reasoning:
            self.emit("reasoning", self.agent, {"text": reasoning})
        text = _text_of(chunk)
        if text:
            self.last_text = (self.last_text + text)[-2000:]
            self.emit("token", self.agent, {"text": text})
        for call in _tool_calls_of(chunk):
            name = call.get("name")
            if not name:
                continue  # partial chunk; the completed call arrives later
            key = str(call.get("id") or name)
            if key in self._seen_calls:
                continue
            self._seen_calls.add(key)
            if name in self._own_tools:
                continue  # our tools emit their own events with timing
            self.emit(
                "tool_call",
                self.agent,
                {"tool": name, "args": call.get("args", {}), "builtin": True},
            )
        self.usage.add(getattr(chunk, "usage_metadata", None))

    def _on_updates(self, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        for _node, update in payload.items():
            if not isinstance(update, dict):
                continue
            for message in update.get("messages", []) or []:
                if isinstance(message, ToolMessage):
                    name = getattr(message, "name", "") or "tool"
                    key = f"{message.tool_call_id}"
                    if key in self._seen_tools:
                        continue
                    self._seen_tools.add(key)
                    if name in self._own_tools:
                        continue
                    self.emit(
                        "tool_result",
                        self.agent,
                        {
                            "tool": name,
                            "ok": getattr(message, "status", "success") != "error",
                            "ms": 0,
                            "log": _text_of(message)[:2000],
                            "builtin": True,
                        },
                    )

    _own_tools: set[str] = set()

    def own_tools(self, names: list[str]) -> None:
        self._own_tools = set(names)


def _usage_from_state(state: dict[str, Any]) -> dict[str, Any] | None:
    messages = state.get("messages") or []
    if not messages:
        return None
    usage = getattr(messages[-1], "usage_metadata", None)
    return usage if isinstance(usage, dict) else None


async def run_stream(
    graph: Any,
    inputs: dict[str, Any] | None,
    config: dict[str, Any],
    translator: StreamTranslator,
) -> dict[str, Any]:
    """Stream a graph run and return the final state. `inputs=None` resumes a checkpoint."""
    stream = graph.astream(
        inputs,
        config=config,
        stream_mode=["messages", "updates", "values"],
        subgraphs=True,
    )
    final: dict[str, Any] = {}
    async for item in stream:
        translator._handle(item)
        if isinstance(item, tuple) and len(item) == 3 and item[1] == "values":
            if isinstance(item[2], dict):
                final = item[2]
        elif isinstance(item, tuple) and len(item) == 2 and item[0] == "values":
            if isinstance(item[1], dict):
                final = item[1]
    return final
