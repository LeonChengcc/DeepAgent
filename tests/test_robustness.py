"""Robustness: broken inputs, concurrency, oversize values, path escapes."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from harness.agents.workorder import WorkOrderError, WorkOrderStore
from harness.contracts import ToolInput, ToolSpec
from harness.process import execute
from harness.tools import StepTracker, build_step_tool


def test_workorder_concurrent_publish_keeps_versions_unique(tmp_path: Path) -> None:
    """Ten racing publishers must not collide on a version number."""
    store = WorkOrderStore(tmp_path / "o.db")
    store.publish("WO-1", "seed", [], {})
    errors: list[Exception] = []

    def worker() -> None:
        try:
            store.publish("WO-1", "concurrent", [], {})
        except WorkOrderError as exc:  # version conflicts are acceptable
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    versions = [order.version for order in store.history("WO-1")]
    assert len(versions) == len(set(versions))
    assert store.head_version("WO-1") == max(versions)


def test_report_json_survives_non_ascii(tmp_path: Path) -> None:
    store = WorkOrderStore(tmp_path / "o.db")
    store.publish("WO-1", "中文目标 ✓", ["验收"], {"arxml": "in/中文.arxml"})
    assert store.latest("WO-1").goal == "中文目标 ✓"
    assert "中文目标" in store.latest("WO-1").render()


def _echo_tool(tmp_path: Path) -> ToolSpec:
    script = tmp_path / "echo.py"
    script.write_text("import sys\nprint(sys.argv[1])", encoding="utf-8")
    import sys

    return ToolSpec(
        id="echo",
        desc="echo",
        exe=sys.executable,
        args=(str(script), "{value}"),
        inputs=(ToolInput(name="value", type="string", required=True),),
        source=str(tmp_path),
    )


def test_very_long_argument_passes_through(tmp_path: Path) -> None:
    spec = _echo_tool(tmp_path)
    value = "x" * 3000
    result = execute(spec, {"value": value}, tmp_path)
    assert result.ok is True
    assert len(result.log.strip()) == 3000


def test_unicode_argument_roundtrip(tmp_path: Path) -> None:
    spec = _echo_tool(tmp_path)
    result = execute(spec, {"value": "中文参数"}, tmp_path)
    assert result.ok is True
    assert "中文参数" in result.log


def test_path_with_spaces(tmp_path: Path) -> None:
    folder = tmp_path / "with space"
    folder.mkdir()
    script = folder / "sp.py"
    script.write_text("print('ok')", encoding="utf-8")
    import sys

    spec = ToolSpec(id="s", desc="d", exe=sys.executable, args=(str(script),), source=str(folder))
    result = execute(spec, {}, tmp_path)
    assert result.ok is True


def test_produces_outside_workspace_is_still_checked(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    workflow = type("W", (), {"id": "w", "name": "w", "steps": (), "step_ids": ()})()
    from harness.contracts import StepSpec, WorkflowSpec

    step = StepSpec(id="a", tool="t", produces=("../escaped.json",))
    wf = WorkflowSpec(id="w", name="w", steps=(step,))
    tracker = StepTracker(workflow=wf)
    tool = build_step_tool(_echo_tool(tmp_path), step, tracker, workspace)
    result = tool.invoke({"value": "v"})
    assert result["ok"] is False
    assert "产物缺失" in result["log"]


def test_tracker_attempt_budget_marks_exhausted() -> None:
    from harness.contracts import StepSpec, WorkflowSpec

    wf = WorkflowSpec(id="w", name="w", steps=(StepSpec(id="a", tool="t"),))
    tracker = StepTracker(workflow=wf, max_attempts=2)
    assert tracker.exhausted is False
    tracker.record_attempt("a")
    assert tracker.exhausted is False
    tracker.record_attempt("a")
    assert tracker.exhausted is True


def test_empty_workflow_is_finished_immediately() -> None:
    from harness.contracts import WorkflowSpec

    tracker = StepTracker(workflow=WorkflowSpec(id="w", name="w", steps=()))
    assert tracker.finished is True
    assert tracker.exhausted is False


def test_index_of_broken_json(tmp_path: Path) -> None:
    """A corrupt config.json must fail the step, not raise."""
    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    spec = ToolSpec(
        id="ecuc_config",
        desc="d",
        exe="x.exe",
        args=("--config", "{input}"),
        inputs=(ToolInput(name="input", type="path", required=True, default=""),),
    )
    from harness.registry import scan

    registry = scan(Path("plugins"), Path("profiles"))
    real = registry.tool("autosar:ecuc_config")
    result = execute(real, {"input": str(bad), "output": str(tmp_path / "o.json"), "module": "*"}, tmp_path)
    assert result.ok is False
    assert "not well-formed" in result.log or "not found" in result.log


def test_missing_exe_does_not_raise(tmp_path: Path) -> None:
    spec = ToolSpec(id="t", desc="d", exe="nope-xyz.exe")
    result = execute(spec, {}, tmp_path)
    assert result.ok is False
    assert result.returncode == -1


def test_renderer_handles_missing_optional_fields(capsys) -> None:
    from harness.render import Renderer

    renderer = Renderer()
    for event in (
        {"type": "tool_call"},
        {"type": "tool_result"},
        {"type": "step_done"},
        {"type": "token"},
        {"type": "note"},
    ):
        renderer.emit(event)
    renderer.close()


def test_events_dir_created(tmp_path: Path) -> None:
    from harness.events import EventBus

    target = tmp_path / "deep" / "nested" / "events.jsonl"
    bus = EventBus(target)
    bus.emit("token", "a", text="x")
    bus.close()
    assert target.exists()
    assert json.loads(target.read_text(encoding="utf-8").strip())["text"] == "x"
