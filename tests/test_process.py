"""Process execution: argv building, encoding fallback, timeout, missing exe."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from harness import process
from harness.contracts import ToolInput, ToolSpec  # noqa: F401


def _python_spec(tmp_path: Path, script: str, *, timeout: int = 20, **kwargs) -> ToolSpec:
    path = tmp_path / "tool.py"
    path.write_text(script, encoding="utf-8")
    return ToolSpec(
        id="t",
        desc="d",
        exe=sys.executable,
        args=(str(path),),
        inputs=kwargs.pop("inputs", ()),
        timeout=timeout,
        source=str(tmp_path / "plugin" / "tools" / "t.yaml"),
        **kwargs,
    )


def test_build_argv_formats(tmp_path: Path) -> None:
    spec = ToolSpec(id="t", desc="d", exe="x.exe", args=("run", "--in", "{input}", "--n", "{n}"))
    argv = process.build_argv(spec, {"input": "a.arxml", "n": "3"})
    assert argv == ["run", "--in", "a.arxml", "--n", "3"]


def test_build_argv_skips_missing_optional_input() -> None:
    """An absent placeholder drops its flag instead of failing the call."""
    spec = ToolSpec(id="t", desc="d", exe="x.exe", args=("run", "--input", "{input}", "--opt", "{opt}"))
    assert process.build_argv(spec, {"input": "a"}) == ["run", "--input", "a"]


def test_build_argv_keeps_placeholder_with_empty_value() -> None:
    spec = ToolSpec(id="t", desc="d", exe="x.exe", args=("--input", "{input}"))
    assert process.build_argv(spec, {"input": ""}) == ["--input", ""]


def test_resolve_exe_missing(tmp_path: Path) -> None:
    spec = ToolSpec(id="t", desc="d", exe="totally-missing-binary-xyz.exe")
    with pytest.raises(process.ProcessError, match="executable not found"):
        process.resolve_exe(spec)


def test_execute_success(tmp_path: Path) -> None:
    spec = _python_spec(tmp_path, "print('hello world')")
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is True
    assert "hello world" in result.log
    assert result.returncode == 0


def test_execute_failure_exit_code(tmp_path: Path) -> None:
    spec = _python_spec(tmp_path, "raise SystemExit(3)")
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is False
    assert result.returncode == 3


def test_execute_timeout_kills_process(tmp_path: Path) -> None:
    spec = _python_spec(tmp_path, "import time\nwhile True:\n    time.sleep(0.2)", timeout=2)
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is False
    assert "timeout" in result.log


def test_execute_reports_utf8_output(tmp_path: Path) -> None:
    spec = _python_spec(
        tmp_path,
        "import sys\nsys.stdout.reconfigure(encoding='utf-8')\nprint('中文输出测试')",
    )
    result = process.execute(spec, {}, tmp_path)
    assert "中文输出测试" in result.log


def test_execute_survives_garbage_bytes(tmp_path: Path) -> None:
    spec = _python_spec(tmp_path, "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe\\x00abc')")
    result = process.execute(spec, {}, tmp_path)
    assert "abc" in result.log


def test_execute_stdin_mode(tmp_path: Path) -> None:
    spec = _python_spec(
        tmp_path,
        "import json,sys\nprint(json.load(sys.stdin)['value'])",
        stdin=True,
    )
    result = process.execute(spec, {"value": "42"}, tmp_path)
    assert result.ok is True
    assert "42" in result.log


def test_stdin_mode_keeps_literal_args_and_drops_templates(tmp_path: Path) -> None:
    spec = ToolSpec(
        id="t", desc="d", exe=sys.executable, args=("sub", "{value}"), stdin=True,
        inputs=(ToolInput(name="value", type="string"),),
    )
    script = tmp_path / "echo_args.py"
    script.write_text("import sys\nprint('|'.join(sys.argv[1:]))", encoding="utf-8")
    spec = ToolSpec(
        id="t", desc="d", exe=sys.executable, args=(str(script), "sub", "{value}"), stdin=True,
        inputs=(ToolInput(name="value", type="string"),),
    )
    result = process.execute(spec, {"value": "ignored"}, tmp_path)
    assert result.ok is True
    assert result.log.strip() == "sub"


def test_execute_missing_exe_is_reported(tmp_path: Path) -> None:
    spec = ToolSpec(id="t", desc="d", exe="definitely-not-here.exe")
    result = process.execute(spec, {}, tmp_path)
    assert result.ok is False
    assert "not found" in result.log


def test_trim_keeps_head_and_tail() -> None:
    text = "A" * 2000 + "B" * 2000 + "C" * 2000
    out = process.trim(text, limit=100)
    assert "omitted" in out
    assert out.startswith("A")
    assert out.endswith("C")


def test_execute_runs_in_workspace(tmp_path: Path) -> None:
    spec = _python_spec(tmp_path, "import os\nprint(os.getcwd())")
    result = process.execute(spec, {}, tmp_path)
    assert tmp_path.name in result.log
