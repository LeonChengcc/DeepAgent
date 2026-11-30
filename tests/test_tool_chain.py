"""End-to-end tool chain over real ARXML, exercising every plugin tool."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.contracts import WorkflowSpec
from harness.process import execute
from harness.registry import ordered_steps


@pytest.fixture(scope="module")
def scripts(autosar_dir: Path) -> Path:
    """Plugin tools are Python scripts; no build step is needed."""
    folder = autosar_dir / "scripts"
    assert (folder / "seed_workspace.py").exists()
    return folder


def _run(registry, tool: str, workspace: Path, **values):
    return _invoke(registry, tool, workspace, values)


def _invoke(registry, tool: str, workspace: Path, values: dict):
    """Run a tool the way the harness does: path inputs are workspace-relative."""
    spec = registry.tool(f"autosar:{tool}")
    coerced = spec.coerce({key: str(val) for key, val in values.items()})
    kinds = {item.name: item.type for item in spec.inputs}
    resolved = {
        key: str((workspace / val).resolve()) if kinds.get(key) == "path" else val
        for key, val in coerced.items()
    }
    result = execute(spec, resolved, workspace, extra_dirs=(workspace,))
    return result


def _is_path(key: str, value: str) -> bool:
    return key in {"input", "output", "index", "config", "manifest", "spec", "baseline", "candidate",
                   "report", "validate", "check", "trace", "diff", "input_dir"} and not value.startswith("-")


def test_every_tool_points_at_an_existing_script(registry, scripts: Path) -> None:
    tools = registry.tools["autosar"]
    assert len(tools) == 12
    for tool_id, spec in tools.items():
        target = Path(spec.source).parent.parent / spec.exe
        assert target.exists(), f"{tool_id} -> {spec.exe} missing"
        assert target.suffix == ".py"


def test_seed_workspace_copies_real_arxml(registry, scripts: Path, workspace: Path) -> None:
    result = _run(registry, "seed_workspace", workspace, scenario="s1", output="spec/requirements.json")
    assert result.ok is True, result.log
    assert (workspace / "in" / "VCUEcuConfiguration.arxml").exists()
    payload = json.loads((workspace / "spec" / "requirements.json").read_text(encoding="utf-8"))
    assert payload["scenario"] == "s1"
    assert payload["requirements"]


def test_seed_workspace_unknown_scenario(registry, scripts: Path, workspace: Path) -> None:
    result = _run(registry, "seed_workspace", workspace, scenario="nope", output="spec/r.json")
    assert result.ok is False
    assert "unknown scenario" in result.log


def test_validate_flags_broken_xml(registry, scripts: Path, workspace: Path) -> None:
    (workspace / "in").mkdir(parents=True)
    (workspace / "in" / "bad.arxml").write_text("<AUTOSAR><AR-PACKAGE></AUTOSAR>", encoding="utf-8")
    result = _run(registry, "arxml_validate", workspace, input="in/bad.arxml", output="out/v.json")
    assert result.ok is False
    assert "not well-formed" in result.log


def test_validate_missing_input(registry, scripts: Path, workspace: Path) -> None:
    result = _run(registry, "arxml_validate", workspace, input="in/ghost.arxml", output="out/v.json")
    assert result.ok is False
    assert "not found" in result.log


def test_full_chain_produces_signed_off_report(registry, scripts: Path, workspace: Path) -> None:
    """The 13-step baseline flow, executed exactly as the workflow declares it."""
    workflow: WorkflowSpec = registry.workflow("autosar:flow_ecuc_baseline")
    for step in ordered_steps(workflow):
        result = _invoke(registry, step.tool, workspace, step.args)
        assert result.ok, f"{step.id} failed: {result.log}"
        for product in step.produces:
            assert (workspace / product).exists(), f"{step.id} missing {product}"

    signoff = json.loads((workspace / "out" / "signoff.json").read_text(encoding="utf-8"))
    assert signoff["signed_off"] is True
    report = json.loads((workspace / "out" / "report.json").read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["summary"]["coverage"] >= 0.9


def test_trace_matrix_reports_gaps_for_impossible_requirement(registry, scripts: Path, workspace: Path) -> None:
    """Scenario s7 declares a requirement the ARXML cannot satisfy."""
    _run(registry, "seed_workspace", workspace, scenario="s7", output="spec/requirements.json")
    _run(registry, "arxml_index", workspace, input="in/ArcCore_EcucDefs_Os.arxml", output="out/index.json")
    result = _run(
        registry,
        "trace_matrix",
        workspace,
        index="out/index.json",
        spec="spec/requirements.json",
        output="out/trace.json",
    )
    assert result.ok is False
    assert "not covered" in result.log
    payload = json.loads((workspace / "out" / "trace.json").read_text(encoding="utf-8"))
    assert payload["gap_count"] == 1
    assert payload["rows"][0]["missing"] == ["NotExistingModule"]


def test_static_check_catches_float_in_header(registry, scripts: Path, workspace: Path) -> None:
    (workspace / "out" / "gen").mkdir(parents=True)
    header = workspace / "out" / "gen" / "Broken_Cfg.h"
    header.write_text(
        "#ifndef BROKEN_CFG_H\n#define BROKEN_CFG_H\n#define X (1.5f)\n#endif\n", encoding="utf-8"
    )
    manifest = workspace / "out" / "manifest.json"
    manifest.write_text(json.dumps({"headers": [str(header)]}), encoding="utf-8")
    result = _run(registry, "static_check", workspace, manifest="out/manifest.json", output="out/check.json")
    assert result.ok is False
    payload = json.loads((workspace / "out" / "check.json").read_text(encoding="utf-8"))
    assert any(item["rule"] == "CFG-001" for item in payload["findings"])


def test_static_check_reports_missing_header(registry, scripts: Path, workspace: Path) -> None:
    manifest = workspace / "out" / "manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({"headers": ["out/gen/Gone_Cfg.h"]}), encoding="utf-8")
    result = _run(registry, "static_check", workspace, manifest="out/manifest.json", output="out/check.json")
    assert result.ok is False
    payload = json.loads((workspace / "out" / "check.json").read_text(encoding="utf-8"))
    assert any(item["rule"] == "CFG-000" for item in payload["findings"])


def test_codegen_without_config_fails(registry, scripts: Path, workspace: Path) -> None:
    bad = workspace / "out" / "config.json"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_text(json.dumps({"modules": []}), encoding="utf-8")
    result = _run(registry, "codegen", workspace, config="out/config.json", output="out/codegen.json")
    assert result.ok is False
    assert "no modules" in result.log


def test_report_merge_missing_section(registry, scripts: Path, workspace: Path) -> None:
    result = _run(
        registry,
        "report_merge",
        workspace,
        validate="out/none.json",
        check="out/none.json",
        trace="out/none.json",
        output="out/report.json",
    )
    assert result.ok is False
    assert "missing or broken input" in result.log


def test_arxml_diff_detects_added_and_removed(registry, scripts: Path, workspace: Path) -> None:
    _run(registry, "seed_workspace", workspace, scenario="s3", output="spec/r1.json")
    _run(registry, "arxml_index", workspace, input="in/ReceiverComponent.arxml", output="out/left.json")
    _run(registry, "seed_workspace", workspace, scenario="s4", output="spec/r2.json")
    _run(registry, "arxml_index", workspace, input="in/SenderComponent.arxml", output="out/right.json")
    result = _run(
        registry,
        "arxml_diff",
        workspace,
        baseline="out/left.json",
        candidate="out/right.json",
        output="out/diff.json",
    )
    assert result.ok is True
    payload = json.loads((workspace / "out" / "diff.json").read_text(encoding="utf-8"))
    assert payload["added_count"] > 0 or payload["removed_count"] > 0


def test_arxml_query_filters_kind(registry, scripts: Path, workspace: Path) -> None:
    _run(registry, "seed_workspace", workspace, scenario="s3", output="spec/r.json")
    _run(registry, "arxml_index", workspace, input="in/ReceiverComponent.arxml", output="out/index.json")
    result = _run(
        registry,
        "arxml_query",
        workspace,
        index="out/index.json",
        kind="R-PORT-PROTOTYPE",
        name="Engine*",
        output="out/ports.json",
    )
    assert result.ok is True
    payload = json.loads((workspace / "out" / "ports.json").read_text(encoding="utf-8"))
    assert payload["count"] >= 1
    assert all(row["name"].startswith("Engine") for row in payload["rows"])


def test_arxml_query_on_non_index(registry, scripts: Path, workspace: Path) -> None:
    (workspace / "out").mkdir(parents=True, exist_ok=True)
    (workspace / "out" / "fake.json").write_text(json.dumps({"nope": 1}), encoding="utf-8")
    result = _run(
        registry,
        "arxml_query",
        workspace,
        index="out/fake.json",
        kind="X",
        output="out/q.json",
    )
    assert result.ok is False
    assert "not an index" in result.log


def test_ecuc_config_module_filter_misses(registry, scripts: Path, workspace: Path) -> None:
    _run(registry, "seed_workspace", workspace, scenario="s1", output="spec/r.json")
    result = _run(
        registry,
        "ecuc_config",
        workspace,
        input="in/VCUEcuConfiguration.arxml",
        output="out/config.json",
        module="NoSuchModule",
    )
    assert result.ok is False
    assert "no ECUC-MODULE-CONFIGURATION-VALUES" in result.log
