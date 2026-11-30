"""Tool layer: visibility guard, ordered steps, produce verification, run_python sandbox."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.contracts import StepSpec, ToolInput, ToolSpec, WorkflowSpec
from harness.tools import (
    StepTracker,
    build_general_tool,
    build_step_tool,
    build_tools_for_agent,
    guard_message,
    run_python,
    visible_tools,
)


def _spec(tmp_path: Path, body: str) -> ToolSpec:
    """A tool that writes its --output argument, so produces can be verified."""
    script = tmp_path / "mk.py"
    script.write_text(
        "import argparse, pathlib\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--output', required=True)\n"
        "p.add_argument('--mode', default='ok')\n"
        "a = p.parse_args()\n"
        "if a.mode == 'fail':\n"
        "    raise SystemExit(1)\n"
        "if a.mode != 'skip':\n"
        "    target = pathlib.Path(a.output)\n"
        f"    {body}\n"
        "    target.parent.mkdir(parents=True, exist_ok=True)\n"
        "    target.write_text('done')\n",
        encoding="utf-8",
    )
    return ToolSpec(
        id="maker",
        desc="write a product",
        exe="__python__",
        args=(str(script), "--output", "{output}", "--mode", "{mode}"),
        inputs=(
            ToolInput(name="output", type="path", required=True),
            ToolInput(name="mode", type="string", required=False, default="ok"),
        ),
        source=str(tmp_path),
    )


@pytest.fixture()
def maker(tmp_path: Path, monkeypatch):
    """A real python-backed tool whose exe resolves to the interpreter."""
    import sys

    import harness.process as process

    spec = _spec(tmp_path, "")
    monkeypatch.setattr(process, "resolve_exe", lambda s, fallback=(): Path(sys.executable))
    return spec


def _workflow(*steps: StepSpec, plugin: str = "") -> WorkflowSpec:
    return WorkflowSpec(id="w", name="w", steps=steps, plugin=plugin)


def test_visible_tools_exposes_single_step(tmp_path: Path) -> None:
    workflow = _workflow(
        StepSpec(id="a", tool="t1", produces=("a.txt",)),
        StepSpec(id="b", tool="t2", produces=("b.txt",)),
    )
    tracker = StepTracker(workflow=workflow)
    assert visible_tools(workflow, tracker, ["general"]) == ["general", "a"]
    tracker.complete("a")
    assert visible_tools(workflow, tracker, ["general"]) == ["general", "b"]
    tracker.complete("b")
    assert visible_tools(workflow, tracker, ["general"]) == ["general"]


def test_same_exe_twice_gets_distinct_step_tools(registry, tmp_path: Path) -> None:
    """index and baseline_index share one exe; they must not collapse into one tool."""
    from harness.contracts import AgentProfile

    workflow = _workflow(
        StepSpec(id="index", tool="arxml_index", produces=("a.json",), args={"output": "a.json"}),
        StepSpec(
            id="baseline_index",
            tool="arxml_index",
            produces=("b.json",),
            args={"output": "b.json"},
        ),
    )
    workflow = WorkflowSpec(
        id=workflow.id, name=workflow.name, steps=workflow.steps, plugin="autosar"
    )
    tracker = StepTracker(workflow=workflow)
    agent = AgentProfile(id="dev", prompt="autosar:dev", state="workorder", tools=())
    tools, general, visible = build_tools_for_agent(
        registry=registry,
        agent=agent,
        workflow=workflow,
        tracker=tracker,
        workspace=tmp_path,
    )
    assert {tool.name for tool in tools} == {"index", "baseline_index"}
    assert visible == ["index"]
    tracker.complete("index")
    assert visible_tools(workflow, tracker, general) == ["baseline_index"]


def test_cannot_skip_step(maker: ToolSpec, tmp_path: Path, registry) -> None:
    workflow = _workflow(
        StepSpec(id="a", tool="arxml_index", produces=("out/a.json",), args={"output": "out/a.json"}),
        StepSpec(id="b", tool="arxml_validate", produces=("out/b.json",), args={"output": "out/b.json"}),
    )
    tracker = StepTracker(workflow=workflow)
    second = build_step_tool(
        registry.tool("autosar:arxml_validate"), workflow.steps[1], tracker, tmp_path
    )
    result = second.invoke({"input": "x.arxml", "output": "out/b.json"})
    assert result["ok"] is False
    assert result["blocked"] is True
    assert "越界" in result["log"]


def test_cannot_go_back_after_completion(maker: ToolSpec, tmp_path: Path) -> None:
    workflow = _workflow(
        StepSpec(id="a", tool="maker", produces=("a.txt",), args={"output": "a.txt"}),
        StepSpec(id="b", tool="maker", produces=("b.txt",), args={"output": "b.txt"}),
    )
    tracker = StepTracker(workflow=workflow)
    first = build_step_tool(maker, workflow.steps[0], tracker, tmp_path)
    assert first.invoke({"output": "a.txt", "mode": "ok"})["ok"] is True
    again = first.invoke({"output": "a.txt", "mode": "ok"})
    assert again["blocked"] is True
    assert "已完成" in again["log"]


def test_missing_product_blocks_progress(maker: ToolSpec, tmp_path: Path) -> None:
    workflow = _workflow(
        StepSpec(id="a", tool="maker", produces=("never.txt",), args={"output": "never.txt"}),
    )
    tracker = StepTracker(workflow=workflow)
    tool = build_step_tool(maker, workflow.steps[0], tracker, tmp_path)
    result = tool.invoke({"output": "never.txt", "mode": "skip"})
    assert result["ok"] is False
    assert "产物缺失" in result["log"]
    assert tracker.done == []


def test_product_present_completes_step(maker: ToolSpec, tmp_path: Path) -> None:
    workflow = _workflow(
        StepSpec(id="a", tool="maker", produces=("ok.txt",), args={"output": "ok.txt"}),
    )
    tracker = StepTracker(workflow=workflow)
    tool = build_step_tool(maker, workflow.steps[0], tracker, tmp_path)
    result = tool.invoke({"output": "ok.txt", "mode": "ok"})
    assert result["ok"] is True
    assert tracker.done == ["a"]
    assert result["progress"] == "1/1"


def test_failed_process_does_not_complete_step(maker: ToolSpec, tmp_path: Path) -> None:
    workflow = _workflow(
        StepSpec(id="a", tool="maker", produces=("x.txt",), args={"output": "x.txt"}),
    )
    tracker = StepTracker(workflow=workflow)
    tool = build_step_tool(maker, workflow.steps[0], tracker, tmp_path)
    result = tool.invoke({"output": "x.txt", "mode": "fail"})
    assert result["ok"] is False
    assert tracker.done == []


def test_step_args_override_model_values(maker: ToolSpec, tmp_path: Path) -> None:
    workflow = _workflow(
        StepSpec(
            id="a",
            tool="maker",
            produces=("forced.txt",),
            args={"output": "forced.txt"},
        ),
    )
    tracker = StepTracker(workflow=workflow)
    tool = build_step_tool(maker, workflow.steps[0], tracker, tmp_path)
    # The model proposes a different path; the step contract wins.
    result = tool.invoke({"output": "model-choice.txt", "mode": "ok"})
    assert result["ok"] is True
    assert (tmp_path / "forced.txt").exists()
    assert not (tmp_path / "model-choice.txt").exists()


def test_guard_message_all_done() -> None:
    workflow = _workflow(StepSpec(id="a", tool="t"))
    tracker = StepTracker(workflow=workflow)
    tracker.complete("a")
    assert "全部完成" in guard_message(workflow, tracker, "a")


def test_tracker_persists_and_resumes(tmp_path: Path) -> None:
    workflow = _workflow(
        StepSpec(id="a", tool="t1"),
        StepSpec(id="b", tool="t2"),
    )
    state_file = tmp_path / "steps.json"
    tracker = StepTracker(workflow=workflow, state_file=state_file)
    tracker.complete("a")
    tracker.record_attempt("b")
    assert state_file.exists()

    resumed = StepTracker(workflow=workflow, state_file=state_file)
    assert resumed.done == ["a"]
    assert resumed.attempts["b"] == 1
    assert resumed.next_step.id == "b"
    assert not resumed.finished


def test_tracker_ignores_corrupt_state(tmp_path: Path) -> None:
    workflow = _workflow(StepSpec(id="a", tool="t1"))
    state_file = tmp_path / "steps.json"
    state_file.write_text("{not json", encoding="utf-8")
    tracker = StepTracker(workflow=workflow, state_file=state_file)
    assert tracker.done == []


def test_tracker_drops_unknown_steps(tmp_path: Path) -> None:
    workflow = _workflow(StepSpec(id="a", tool="t1"))
    state_file = tmp_path / "steps.json"
    state_file.write_text(json.dumps({"done": ["a", "ghost"]}), encoding="utf-8")
    tracker = StepTracker(workflow=workflow, state_file=state_file)
    assert tracker.done == ["a"]


def test_run_python_returns_result(tmp_path: Path) -> None:
    result = run_python("result = sum(range(10))", tmp_path)
    assert result["ok"] is True
    assert result["result"] == "45"


def test_run_python_blocks_import(tmp_path: Path) -> None:
    result = run_python("import os\nresult = 1", tmp_path)
    assert result["ok"] is False
    assert "import" in result["log"].lower() or "None" in result["log"]


def test_run_python_timeout(tmp_path: Path) -> None:
    result = run_python("result = 0\nwhile True:\n    result += 1", tmp_path, timeout=2)
    assert result["ok"] is False
    assert "超时" in result["log"]


def test_run_python_captures_errors(tmp_path: Path) -> None:
    result = run_python("result = 1 / 0", tmp_path)
    assert result["ok"] is False
    assert "ZeroDivision" in result["log"]


def test_run_python_missing_allowed_builtin(tmp_path: Path) -> None:
    result = run_python("result = open('x.txt')", tmp_path)
    assert result["ok"] is False


def test_unknown_argument_becomes_tool_failure(maker: ToolSpec, tmp_path: Path) -> None:
    """A stray argument from the model must not crash the run."""
    workflow = _workflow(
        StepSpec(id="a", tool="maker", produces=("x.txt",), args={"output": "x.txt"}),
    )
    tracker = StepTracker(workflow=workflow)
    tool = build_step_tool(maker, workflow.steps[0], tracker, tmp_path)
    result = tool.invoke({"output": "x.txt", "mode": "ok", "artifacts": ["oops"]})
    assert result["ok"] is False
    assert "unknown arguments" in result["log"]
    assert tracker.done == []


def test_wrong_argument_type_becomes_tool_failure(tmp_path: Path) -> None:
    spec = ToolSpec(
        id="t",
        desc="d",
        exe="x.exe",
        args=("--n", "{n}"),
        inputs=(ToolInput(name="n", type="int"),),
        source=str(tmp_path),
    )
    tool = build_general_tool(spec, tmp_path)
    result = tool.invoke({"n": "not-an-int"})
    assert result["ok"] is False
    assert "must be an integer" in result["log"]


def test_build_general_tool_writes_output(maker: ToolSpec, tmp_path: Path) -> None:
    tool = build_general_tool(maker, tmp_path)
    result = tool.invoke({"output": "gen.txt", "mode": "ok"})
    assert result["ok"] is True
    assert (tmp_path / "gen.txt").exists()


def test_build_tools_for_agent_includes_run_python(tmp_path: Path, registry) -> None:
    from harness.contracts import AgentProfile

    agent = AgentProfile(
        id="dev",
        prompt="autosar:dev",
        state="workorder",
        workflow="autosar:flow_ecuc_baseline",
        tools=("autosar:run_python",),
    )
    workflow = registry.workflow("autosar:flow_ecuc_baseline")
    tracker = StepTracker(workflow=workflow)
    tools, general, visible = build_tools_for_agent(
        registry=registry,
        agent=agent,
        workflow=workflow,
        tracker=tracker,
        workspace=tmp_path,
    )
    names = {tool.name for tool in tools}
    assert "run_python" in names
    assert len(general) == 1
    assert visible == ["run_python", "seed"]
