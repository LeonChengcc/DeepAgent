"""Stream translation: tokens, reasoning, builtin tool calls, usage accounting."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessageChunk, ToolMessage

from harness.streaming import StreamTranslator, Usage, _reasoning_of, _text_of


class _Collector:
    def __init__(self) -> None:
        self.events: list[tuple[str, str, dict[str, Any]]] = []

    def __call__(self, kind: str, agent: str, payload: dict[str, Any]) -> None:
        self.events.append((kind, agent, payload))

    def kinds(self) -> list[str]:
        return [item[0] for item in self.events]


def test_text_of_string_content() -> None:
    assert _text_of(AIMessageChunk(content="hello")) == "hello"


def test_text_of_block_content() -> None:
    chunk = AIMessageChunk(content=[{"type": "text", "text": "a"}, {"type": "text", "text": "b"}])
    assert _text_of(chunk) == "ab"


def test_reasoning_from_additional_kwargs() -> None:
    chunk = AIMessageChunk(content="", additional_kwargs={"reasoning_content": "why"})
    assert _reasoning_of(chunk) == "why"


def test_reasoning_from_content_blocks() -> None:
    chunk = AIMessageChunk(content=[{"type": "reasoning", "text": "because"}])
    assert _reasoning_of(chunk) == "because"


def test_tokens_are_emitted_once() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    translator._handle(("", "messages", (AIMessageChunk(content="hi"), {})))
    assert collector.kinds() == ["token"]
    assert collector.events[0][2]["text"] == "hi"


def test_reasoning_emitted() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    translator._handle(
        ("", "messages", (AIMessageChunk(content="", additional_kwargs={"reasoning_content": "r"}), {}))
    )
    assert collector.kinds() == ["reasoning"]


def test_usage_is_accumulated() -> None:
    usage = Usage()
    usage.add({"input_tokens": 10, "output_tokens": 2})
    usage.add({"input_tokens": 5, "output_tokens": 1})
    assert (usage.input_tokens, usage.output_tokens) == (15, 3)
    assert usage.elapsed.endswith("s")


def test_builtin_tool_call_emitted_once() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    chunk = AIMessageChunk(
        content="",
        tool_calls=[{"name": "read_file", "args": {"path": "a"}, "id": "call-1"}],
    )
    translator._handle(("", "messages", (chunk, {})))
    translator._handle(("", "messages", (chunk, {})))
    assert collector.kinds() == ["tool_call"]
    assert collector.events[0][2]["builtin"] is True


def test_partial_tool_call_without_name_is_skipped() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    translator._handle(("", "messages", (AIMessageChunk(content="", tool_calls=[{"name": "", "args": {}, "id": "c0"}]), {})))
    assert collector.kinds() == []


def test_own_tools_do_not_duplicate_events() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    translator.own_tools(["seed_workspace"])
    chunk = AIMessageChunk(
        content="",
        tool_calls=[{"name": "seed_workspace", "args": {}, "id": "c1"}],
    )
    translator._handle(("", "messages", (chunk, {})))
    assert collector.kinds() == []


def test_tool_message_result_emitted() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    message = ToolMessage(content="done", tool_call_id="c1", name="read_file")
    translator._handle(("", "updates", {"model": {"messages": [message]}}))
    assert collector.kinds() == ["tool_result"]
    assert collector.events[0][2]["ok"] is True


def test_error_tool_message_marks_failure() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    message = ToolMessage(content="boom", tool_call_id="c2", name="read_file", status="error")
    translator._handle(("", "updates", {"model": {"messages": [message]}}))
    assert collector.events[0][2]["ok"] is False


def test_malformed_payloads_ignored() -> None:
    collector = _Collector()
    translator = StreamTranslator("dev", collector)
    translator._handle("not-a-tuple")
    translator._handle(("", "unknown-mode", {}))
    translator._handle(("", "updates", "not a dict"))
    translator._handle(("", "messages", ("only-one",)))
    assert collector.kinds() == []
