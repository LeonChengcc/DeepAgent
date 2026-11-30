"""Events, rendering and config merging."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.config import ConfigError, load
from harness.events import EventBus, read_events
from harness.render import NullRenderer, Renderer


def test_event_bus_sequences(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    bus = EventBus(path)
    first = bus.emit("tool_call", "dev", tool="t", args={"a": 1})
    second = bus.emit("step_done", "dev", step="s1")
    bus.close()
    assert first["seq"] == 1
    assert second["seq"] == 2
    assert first["type"] == "tool_call"
    assert first["agent"] == "dev"


def test_event_bus_rejects_unknown_type() -> None:
    bus = EventBus()
    with pytest.raises(ValueError, match="unknown event type"):
        bus.emit("nope")


def test_events_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    with EventBus(path) as bus:
        bus.emit("token", "intake", text="你好")
        bus.emit("error", "dev", message="boom")
    events = list(read_events(path))
    assert [item["type"] for item in events] == ["token", "error"]
    assert events[0]["text"] == "你好"


def test_read_events_skips_broken_lines(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text('{"seq":1,"type":"token"}\nnot json\n', encoding="utf-8")
    events = list(read_events(path))
    assert len(events) == 1


def test_read_events_missing_file(tmp_path: Path) -> None:
    assert list(read_events(tmp_path / "nope.jsonl")) == []


def test_renderer_consumes_all_types(capsys) -> None:
    renderer = Renderer()
    for event in (
        {"type": "reasoning", "text": "thinking hard"},
        {"type": "tool_call", "tool": "t", "args": {"a": 1}, "step": "s"},
        {"type": "tool_result", "tool": "t", "ok": True, "ms": 12, "log": "fine"},
        {"type": "tool_result", "tool": "t", "ok": False, "ms": 5, "log": "bad"},
        {"type": "step_done", "step": "s", "progress": "1/2"},
        {"type": "error", "message": "boom"},
        {"type": "note", "message": "hello"},
    ):
        renderer.emit(event)
    renderer.close()


def test_renderer_truncates_long_reasoning(capsys) -> None:
    renderer = Renderer()
    renderer.emit({"type": "reasoning", "text": "\n".join(f"line{i}" for i in range(20))})
    renderer.flush()
    captured = capsys.readouterr().out
    assert "还有" in captured


def test_renderer_ignores_unknown_type() -> None:
    Renderer().emit({"type": "mystery"})


def test_null_renderer_is_silent() -> None:
    renderer = NullRenderer()
    renderer.emit({"type": "token", "text": "x"})
    renderer.close()


def test_status_line_renders() -> None:
    renderer = Renderer()
    renderer.status("WO-1 v1", (100, 20), "1m20s", "2/13 步")


def test_renderer_survives_broken_event() -> None:
    renderer = Renderer()
    renderer.emit({"type": "tool_result"})
    renderer.emit({"type": "reasoning"})
    renderer.close()


def test_config_missing_model_name(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text("HARNESS_MODEL_BASE_URL=http://x/v1\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.delenv("HARNESS_MODEL_NAME", raising=False)
    with pytest.raises(ConfigError, match="HARNESS_MODEL_NAME"):
        load(tmp_path)


def test_config_missing_base_url(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text("HARNESS_MODEL_NAME=m\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("{}\n", encoding="utf-8")
    monkeypatch.delenv("HARNESS_MODEL_BASE_URL", raising=False)
    with pytest.raises(ConfigError, match="HARNESS_MODEL_BASE_URL"):
        load(tmp_path)


def test_config_merges_files(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text(
        "HARNESS_MODEL_NAME=m\nHARNESS_MODEL_BASE_URL=http://x/v1\nHARNESS_API_KEY=k\n"
        "HARNESS_TEMPERATURE=0\nHARNESS_MAX_TOKENS=512\n",
        encoding="utf-8",
    )
    (tmp_path / "config.yaml").write_text(
        "paths:\n  workspaces: ws\nagent:\n  max_iterations: 7\nrender:\n  reasoning_lines: 3\n",
        encoding="utf-8",
    )
    for key in ("HARNESS_MODEL_NAME", "HARNESS_MODEL_BASE_URL", "HARNESS_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    config = load(tmp_path)
    assert config.model.name == "m"
    assert config.model.temperature == 0.0
    assert config.model.max_tokens == 512
    assert config.agent.max_iterations == 7
    assert config.render.reasoning_lines == 3
    assert config.paths.workspaces == tmp_path / "ws"
    assert config.model.masked() in {"***", "k"}


def test_config_defaults_when_yaml_missing(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text(
        "HARNESS_MODEL_NAME=m\nHARNESS_MODEL_BASE_URL=http://x/v1\n", encoding="utf-8"
    )
    for key in ("HARNESS_MODEL_NAME", "HARNESS_MODEL_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    config = load(tmp_path)
    assert config.agent.max_iterations == 50
    assert config.paths.plugins == tmp_path / "plugins"


def test_config_invalid_yaml(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "HARNESS_MODEL_NAME=m\nHARNESS_MODEL_BASE_URL=http://x/v1\n", encoding="utf-8"
    )
    (tmp_path / "config.yaml").write_text("just a string\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load(tmp_path)


def test_paths_ensure_creates_dirs(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".env").write_text(
        "HARNESS_MODEL_NAME=m\nHARNESS_MODEL_BASE_URL=http://x/v1\n", encoding="utf-8"
    )
    for key in ("HARNESS_MODEL_NAME", "HARNESS_MODEL_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    config = load(tmp_path)
    config.paths.ensure()
    assert config.paths.workspaces.exists()
    assert config.paths.data.exists()
