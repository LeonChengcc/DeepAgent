"""Contract loading: happy paths and malformed plugin files."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from harness.contracts import (
    ContractError,
    StepSpec,
    ToolSpec,
    load_profile,
    load_tool,
    load_workflow,
)


def _write(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, allow_unicode=True), encoding="utf-8")
    return path


def test_load_tool_from_repo(autosar_dir: Path) -> None:
    spec = load_tool(autosar_dir / "tools" / "arxml_index.yaml", "autosar")
    assert spec.id == "arxml_index"
    assert spec.exe.endswith(".exe")
    assert spec.timeout == 180
    schema = spec.json_schema()
    assert schema["required"] == ["input", "output"]
    assert spec.coerce({"input": "a.arxml", "output": "b.json"}) == {
        "input": "a.arxml",
        "output": "b.json",
    }


def test_tool_id_must_match_filename(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "tools" / "mismatch.yaml",
        {"id": "other", "desc": "d", "exe": "bin/x.exe", "args": [], "inputs": {}},
    )
    with pytest.raises(ContractError, match="must match file name"):
        load_tool(path, "p")


def test_tool_missing_required_field(tmp_path: Path) -> None:
    path = _write(tmp_path / "tools" / "t.yaml", {"id": "t", "exe": "bin/x.exe"})
    with pytest.raises(ContractError, match="desc"):
        load_tool(path, "p")


def test_tool_unknown_input_type(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "tools" / "t.yaml",
        {
            "id": "t",
            "desc": "d",
            "exe": "bin/x.exe",
            "args": [],
            "inputs": {"a": {"type": "float"}},
        },
    )
    with pytest.raises(ContractError, match="unknown type"):
        load_tool(path, "p")


def test_tool_args_reference_undeclared_input(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "tools" / "t.yaml",
        {"id": "t", "desc": "d", "exe": "bin/x.exe", "args": ["{nope}"], "inputs": {}},
    )
    with pytest.raises(ContractError, match="undeclared input"):
        load_tool(path, "p")


def test_coerce_rejects_unknown_argument() -> None:
    spec = ToolSpec(
        id="t",
        desc="d",
        exe="x.exe",
        inputs=(),
        args=(),
    )
    with pytest.raises(ContractError, match="unknown arguments"):
        spec.coerce({"extra": "1"})


def test_coerce_rejects_bad_int() -> None:
    path = Path(__file__).resolve().parent.parent / "plugins" / "autosar" / "tools" / "arxml_index.yaml"
    spec = load_tool(path, "autosar")
    spec = ToolSpec(
        id=spec.id,
        desc=spec.desc,
        exe=spec.exe,
        inputs=(
            *spec.inputs,
            __import__("harness.contracts", fromlist=["ToolInput"]).ToolInput(
                name="count", type="int", required=False
            ),
        ),
        args=spec.args,
    )
    with pytest.raises(ContractError, match="must be an integer"):
        spec.coerce({"input": "a", "output": "b", "count": "abc"})


def test_workflow_duplicate_step(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "workflows" / "w.yaml",
        {
            "id": "w",
            "steps": [
                {"id": "a", "tool": "t"},
                {"id": "a", "tool": "t"},
            ],
        },
    )
    with pytest.raises(ContractError, match="duplicate step id"):
        load_workflow(path, "p")


def test_workflow_unknown_needs(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "workflows" / "w.yaml",
        {"id": "w", "steps": [{"id": "a", "tool": "t", "needs": ["ghost"]}]},
    )
    with pytest.raises(ContractError, match="unknown step"):
        load_workflow(path, "p")


def test_workflow_empty_steps(tmp_path: Path) -> None:
    path = _write(tmp_path / "workflows" / "w.yaml", {"id": "w", "steps": []})
    with pytest.raises(ContractError, match="non-empty"):
        load_workflow(path, "p")


def test_workflow_requires_step_args_mapping(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "workflows" / "w.yaml",
        {"id": "w", "steps": [{"id": "a", "tool": "t", "args": ["not", "a", "map"]}]},
    )
    with pytest.raises(ContractError, match="must be a mapping"):
        load_workflow(path, "p")


def test_step_args_are_loaded(autosar_dir: Path) -> None:
    workflow = load_workflow(autosar_dir / "workflows" / "flow_ecuc_baseline.yaml", "autosar")
    seed = workflow.step("seed")
    assert seed is not None
    assert seed.args["scenario"] == "s1"
    assert StepSpec(id="x", tool="y").args == {}


def test_profile_state_must_be_known(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "profiles" / "p.yaml",
        {"id": "p", "agents": {"a": {"prompt": "p:x", "state": "weird"}}},
    )
    with pytest.raises(ContractError, match="state must be"):
        load_profile(path)


def test_profile_unknown_agent_access(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "profiles" / "p.yaml",
        {"id": "p", "agents": {"intake": {"prompt": "p:x"}}},
    )
    profile = load_profile(path)
    with pytest.raises(ContractError, match="no agent named 'dev'"):
        profile.agent("dev")


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(ContractError, match="file not found"):
        load_tool(tmp_path / "nope.yaml", "p")
