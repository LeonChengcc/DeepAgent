"""Registry scanning, reference resolution and profile validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from harness.contracts import ContractError
from harness.registry import ordered_steps, scan


def test_scan_repo_plugins(registry) -> None:
    assert "autosar" in registry.plugins
    assert len(registry.tools["autosar"]) == 12
    assert len(registry.workflows["autosar"]) == 6
    assert len(registry.skills["autosar"]) == 2
    assert len(registry.prompts["autosar"]) == 2
    assert "autosar" in registry.profiles


def test_sample_workflows_have_at_least_ten_steps(registry) -> None:
    for workflow in registry.workflows["autosar"].values():
        if workflow.input_keys:
            continue
        assert len(workflow.steps) >= 10, f"{workflow.id} has {len(workflow.steps)} steps"


def test_every_workflow_step_tool_resolves(registry) -> None:
    for workflow in registry.workflows["autosar"].values():
        tools = registry.step_tools(workflow)
        assert set(tools) == {step.id for step in workflow.steps}


def test_workflows_chain_outputs_to_inputs(registry) -> None:
    """At least one step must consume a path produced by an earlier step."""
    for workflow in registry.workflows["autosar"].values():
        if workflow.input_keys:
            continue
        produced: set[str] = set()
        chained = 0
        for step in ordered_steps(workflow):
            for value in step.args.values():
                if isinstance(value, str) and value in produced:
                    chained += 1
            produced.update(step.produces)
        assert chained >= 5, f"{workflow.id} only chains {chained} paths"


def test_profile_resolves_cleanly(registry) -> None:
    profile = registry.profile("autosar")
    assert registry.validate_profile(profile) == []
    assert profile.agent("dev").workflow == "autosar:flow_ecuc_baseline"
    assert profile.agent("intake").state == "conversation"
    assert profile.agent("dev").state == "workorder"


def test_unknown_reference_raises(registry) -> None:
    with pytest.raises(ContractError, match="unknown tool reference"):
        registry.tool("autosar:ghost")


def test_reference_without_colon_raises(registry) -> None:
    with pytest.raises(ContractError, match="plugin:name"):
        registry.tool("nocolon")


def test_validate_profile_reports_missing_skill(tmp_path: Path, plugins_dir: Path) -> None:
    from harness.contracts import ProfileSpec, AgentProfile

    registry = scan(plugins_dir, tmp_path)
    profile = ProfileSpec(
        id="p",
        agents={"dev": AgentProfile(id="dev", prompt="autosar:ghost", skills=("autosar:ghost",))},
    )
    problems = registry.validate_profile(profile)
    assert any("prompt" in item for item in problems)
    assert any("skill" in item for item in problems)


def test_scan_skips_plugin_without_manifest(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    (plugins / "broken").mkdir(parents=True)
    registry = scan(plugins, tmp_path / "profiles")
    assert registry.warnings
    assert "broken" in registry.warnings[0]


def test_scan_collects_contract_errors(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    plugin = plugins / "p"
    (plugin / "tools").mkdir(parents=True)
    (plugin / "plugin.yaml").write_text("id: p\nversion: 1.0.0\n", encoding="utf-8")
    (plugin / "tools" / "bad.yaml").write_text(
        yaml.safe_dump({"id": "bad"}), encoding="utf-8"
    )
    registry = scan(plugins, tmp_path / "profiles")
    assert any("desc" in item for item in registry.warnings)


def test_duplicate_plugin_id_keeps_first(tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    for name in ("a", "b"):
        root = plugins / name
        (root / "tools").mkdir(parents=True)
        (root / "plugin.yaml").write_text("id: same\nversion: 1.0.0\n", encoding="utf-8")
    registry = scan(plugins, tmp_path / "profiles")
    assert list(registry.plugins) == ["same"]
    assert any("duplicate plugin id" in item for item in registry.warnings)


def test_ordered_steps_respects_needs() -> None:
    from harness.contracts import StepSpec, WorkflowSpec

    workflow = WorkflowSpec(
        id="w",
        name="w",
        steps=(
            StepSpec(id="c", tool="t", needs=("b",)),
            StepSpec(id="a", tool="t"),
            StepSpec(id="b", tool="t", needs=("a",)),
        ),
    )
    assert [step.id for step in ordered_steps(workflow)] == ["a", "b", "c"]


def test_ordered_steps_detects_cycle() -> None:
    from harness.contracts import StepSpec, WorkflowSpec

    workflow = WorkflowSpec(
        id="w",
        name="w",
        steps=(
            StepSpec(id="a", tool="t", needs=("b",)),
            StepSpec(id="b", tool="t", needs=("a",)),
        ),
    )
    with pytest.raises(ContractError, match="cyclic"):
        ordered_steps(workflow)
