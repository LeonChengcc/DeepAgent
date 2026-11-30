"""Extensibility: adding a tool, workflow, skill or agent needs no platform code.

These tests build a throwaway plugin and drive it through the real assembly path,
proving the registry contract rather than the autosar plugin specifically.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

from harness.contracts import AgentProfile, ProfileSpec
from harness.registry import scan
from harness.tools import StepTracker, build_tools_for_agent


def _write(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    return path


def _tool_script(root: Path) -> Path:
    script = root / "scripts" / "emit.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "import argparse, pathlib\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--output', required=True)\n"
        "a = p.parse_args()\n"
        "t = pathlib.Path(a.output); t.parent.mkdir(parents=True, exist_ok=True)\n"
        "t.write_text('ok')\n",
        encoding="utf-8",
    )
    return script


def _new_plugin(root: Path, script: Path) -> Path:
    (root / "plugins").mkdir(parents=True, exist_ok=True)
    plugin = root / "plugins" / "demo"
    _write(plugin / "plugin.yaml", {"id": "demo", "version": "0.1.0"})
    _write(
        plugin / "tools" / "emit.yaml",
        {
            "id": "emit",
            "desc": "emit a product",
            "exe": sys.executable,
            "args": [str(script), "--output", "{output}"],
            "inputs": {"output": {"type": "path", "required": True, "desc": "product path"}},
        },
    )
    _write(
        plugin / "workflows" / "two.yaml",
        {
            "id": "two",
            "name": "two steps",
            "steps": [
                {"id": "first", "tool": "emit", "produces": ["a.txt"], "args": {"output": "a.txt"}},
                {"id": "second", "tool": "emit", "produces": ["b.txt"], "args": {"output": "b.txt"}},
            ],
        },
    )
    skill = plugin / "skills" / "demo-skill" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text("---\nname: demo-skill\ndescription: demo\n---\n\n# Demo\n", encoding="utf-8")
    (plugin / "prompts").mkdir(parents=True, exist_ok=True)
    (plugin / "prompts" / "dev.md").write_text("you are a demo agent", encoding="utf-8")
    return plugin


def test_new_plugin_is_picked_up_without_platform_change(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    script = _tool_script(root)
    _new_plugin(root, script)
    profiles = root / "profiles"
    _write(
        profiles / "demo.yaml",
        {
            "id": "demo",
            "agents": {
                "dev": {
                    "prompt": "demo:dev",
                    "state": "workorder",
                    "workflow": "demo:two",
                    "skills": ["demo:demo-skill"],
                }
            },
        },
    )
    registry = scan(root / "plugins", profiles)
    assert registry.warnings == []
    assert set(registry.tools["demo"]) == {"emit"}
    assert registry.validate_profile(registry.profile("demo")) == []
    assert registry.workflow("demo:two").step_ids == ("first", "second")


def test_new_plugin_workflow_runs_through_the_same_tool_layer(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    script = _tool_script(root)
    _new_plugin(root, script)
    registry = scan(root / "plugins", root / "profiles")
    workflow = registry.workflow("demo:two")
    workspace = tmp_path / "ws"
    tracker = StepTracker(workflow=workflow)
    agent = AgentProfile(id="dev", prompt="demo:dev", state="workorder")

    tools, general, visible = build_tools_for_agent(
        registry=registry,
        agent=agent,
        workflow=workflow,
        tracker=tracker,
        workspace=workspace,
    )
    assert visible == ["first"]
    by_name = {tool.name: tool for tool in tools}
    assert by_name["first"].invoke({"output": "a.txt"})["ok"] is True
    assert (workspace / "a.txt").exists()
    # second is exposed only after first completes
    assert set(by_name) == {"first", "second"}
    assert by_name["second"].invoke({"output": "b.txt"})["ok"] is True
    assert tracker.finished


def test_adding_a_second_agent_needs_only_a_profile(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    script = _tool_script(root)
    _new_plugin(root, script)
    profiles = root / "profiles"
    profile = _write(
        profiles / "two-agents.yaml",
        {
            "id": "two-agents",
            "agents": {
                "intake": {"prompt": "demo:dev", "state": "conversation"},
                "dev": {"prompt": "demo:dev", "state": "workorder", "workflow": "demo:two"},
            },
        },
    )
    from harness.contracts import load_profile

    spec = load_profile(profile)
    assert set(spec.agents) == {"intake", "dev"}
    assert spec.agent("intake").state == "conversation"
    assert spec.agent("dev").workflow == "demo:two"


def test_broken_new_plugin_reports_instead_of_crashing(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    plugin = root / "plugins" / "bad"
    _write(plugin / "plugin.yaml", {"id": "bad", "version": "0.1.0"})
    _write(plugin / "tools" / "t.yaml", {"id": "t", "desc": "d", "exe": "x.exe", "args": ["{ghost}"]})
    registry = scan(root / "plugins", root / "profiles")
    assert any("undeclared input" in warning for warning in registry.warnings)


def test_workflow_with_ten_steps_still_exposes_one_tool(tmp_path: Path) -> None:
    """The guard scales: only the current step is visible no matter the length."""
    root = tmp_path / "repo"
    script = _tool_script(root)
    plugin = _new_plugin(root, script)
    steps = [
        {"id": f"step{i:02d}", "tool": "emit", "produces": [f"p{i}.txt"], "args": {"output": f"p{i}.txt"}}
        for i in range(12)
    ]
    _write(plugin / "workflows" / "long.yaml", {"id": "long", "name": "long", "steps": steps})
    registry = scan(root / "plugins", root / "profiles")
    workflow = registry.workflow("demo:long")
    tracker = StepTracker(workflow=workflow)
    agent = AgentProfile(id="dev", prompt="demo:dev", state="workorder")
    _, _, visible = build_tools_for_agent(
        registry=registry,
        agent=agent,
        workflow=workflow,
        tracker=tracker,
        workspace=tmp_path / "ws",
    )
    assert len(visible) == 1
    assert visible == ["step00"]
    for index in range(12):
        tracker.complete(f"step{index:02d}")
    assert tracker.finished
