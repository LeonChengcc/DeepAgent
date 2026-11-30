"""Python-script tools: launched through the interpreter, no build step."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from harness import process
from harness.contracts import ToolInput, ToolSpec


def _script_tool(tmp_path: Path, body: str, **kwargs) -> ToolSpec:
    script = tmp_path / "tool.py"
    script.write_text(body, encoding="utf-8")
    return ToolSpec(
        id="t",
        desc="d",
        exe=str(script),
        args=(),
        inputs=kwargs.pop("inputs", ()),
        source=str(tmp_path / "plugin" / "tools" / "t.yaml"),
        **kwargs,
    )


def test_py_is_recognised_as_script(tmp_path: Path) -> None:
    assert process.is_script(Path("a/tool.py")) is True
    assert process.is_script(Path("a/tool.pyw")) is True
    assert process.is_script(Path("a/tool.exe")) is False
    assert process.is_script(Path("a/tool")) is False


def test_script_runs_through_interpreter(tmp_path: Path) -> None:
    spec = _script_tool(tmp_path, "import sys\nprint('argv0', sys.argv[0].endswith('tool.py'))")
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is True
    assert "argv0 True" in result.log


def test_script_receives_arguments(tmp_path: Path) -> None:
    script = tmp_path / "tool.py"
    script.write_text(
        "import argparse, pathlib\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--output', required=True)\n"
        "a = p.parse_args()\n"
        "pathlib.Path(a.output).write_text('written')\n",
        encoding="utf-8",
    )
    spec = ToolSpec(
        id="t",
        desc="d",
        exe=str(script),
        args=("--output", "{output}"),
        inputs=(ToolInput(name="output", type="path", required=True),),
        source=str(tmp_path / "plugin" / "tools" / "t.yaml"),
    )
    target = tmp_path / "out.txt"
    result = process.execute(spec, {"output": str(target)}, tmp_path)
    assert result.ok is True
    assert target.read_text(encoding="utf-8") == "written"


def test_script_exit_code_propagates(tmp_path: Path) -> None:
    spec = _script_tool(tmp_path, "raise SystemExit(7)")
    assert process.execute(spec, {}, tmp_path).returncode == 7


def test_script_stderr_is_captured(tmp_path: Path) -> None:
    spec = _script_tool(tmp_path, "import sys\nprint('boom', file=sys.stderr)\nraise SystemExit(1)")
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is False
    assert "boom" in result.log


def test_script_chinese_output_is_utf8(tmp_path: Path) -> None:
    spec = _script_tool(tmp_path, "print('中文输出')")
    result = process.execute(spec, {}, tmp_path)
    assert "中文输出" in result.log


def test_script_runs_in_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    spec = _script_tool(tmp_path, "import os\nprint(os.getcwd())")
    result = process.execute(spec, {}, workspace)
    assert str(workspace).lower() in result.log.lower()


def test_script_timeout(tmp_path: Path) -> None:
    spec = _script_tool(tmp_path, "import time\nwhile True: time.sleep(0.1)", timeout=2)
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is False
    assert "timeout" in result.log


def test_missing_script_reports_clearly(tmp_path: Path) -> None:
    spec = ToolSpec(id="t", desc="d", exe="scripts/ghost.py", source=str(tmp_path / "p" / "t.yaml"))
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is False
    assert "not found" in result.log


def test_harness_python_override(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HARNESS_PYTHON", sys.executable)
    assert process.python_executable() == sys.executable


def test_harness_python_used_in_command(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_PYTHON", "C:/custom/python.exe")
    script = Path("a/tool.py")
    assert process.build_command(script, ["x"])[0] == "C:/custom/python.exe"


def test_binary_command_is_not_prefixed(tmp_path: Path) -> None:
    assert process.build_command(Path("a/tool.exe"), ["x"]) == [os.path.join("a", "tool.exe"), "x"]


def test_script_with_spaces_in_path(tmp_path: Path) -> None:
    folder = tmp_path / "with space"
    folder.mkdir()
    script = folder / "tool.py"
    script.write_text("print('spaced ok')", encoding="utf-8")
    spec = ToolSpec(id="t", desc="d", exe=str(script), source=str(folder / "t.yaml"))
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is True
    assert "spaced ok" in result.log
