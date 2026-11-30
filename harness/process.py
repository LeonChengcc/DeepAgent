"""Tool process execution with encoding fallback and process-tree kill.

A tool's `exe` may be a real binary or a Python script. Scripts are launched with
the interpreter running the harness (or `HARNESS_PYTHON`), so plugins ship as
plain `.py` files without a compile step.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .contracts import ToolSpec

_FALLBACK_ENCODINGS = ("utf-8", "gbk", "latin-1")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SCRIPT_SUFFIXES = (".py", ".pyw")
"""Suffixes treated as Python tools rather than native executables."""


class ProcessError(RuntimeError):
    """Raised for structural problems (missing exe, bad template)."""


@dataclass(frozen=True)
class ExecResult:
    ok: bool
    log: str
    returncode: int
    ms: int

    def as_dict(self) -> dict[str, object]:
        return {"ok": self.ok, "log": self.log, "returncode": self.returncode, "ms": self.ms}


def _decode(raw: bytes, preferred: str | None) -> str:
    order = [preferred] if preferred else []
    order += [item for item in _FALLBACK_ENCODINGS if item != preferred]
    for encoding in order:
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def trim(text: str, limit: int = 4000) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return f"{text[: limit // 2]}\n... [{len(text) - limit} chars omitted] ...\n{text[-limit // 2:]}"


def python_executable() -> str:
    """Interpreter for `.py` tools; `HARNESS_PYTHON` wins for deployments."""
    override = os.environ.get("HARNESS_PYTHON", "").strip()
    if override:
        return override
    return sys.executable


def is_script(path: Path) -> bool:
    return path.suffix.lower() in SCRIPT_SUFFIXES


def resolve_exe(spec: ToolSpec, fallback_dirs: tuple[Path, ...] = ()) -> Path:
    """Resolve the exe declared in a tool spec relative to its plugin directory."""
    candidates = [spec.plugin_dir / spec.exe]
    candidates += [base / spec.exe for base in fallback_dirs]
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    if not is_script(Path(spec.exe)):
        resolved = shutil.which(spec.exe)
        if resolved:
            return Path(resolved)
    raise ProcessError(f"tool '{spec.id}': executable not found: {spec.exe}")


def build_command(exe: Path, args: list[str]) -> list[str]:
    """Prefix a Python tool with its interpreter; binaries run as themselves."""
    if is_script(exe):
        return [python_executable(), "-X", "utf8", str(exe), *args]
    return [str(exe), *args]


def build_argv(spec: ToolSpec, values: dict[str, str]) -> list[str]:
    """Build argv from the tool template.

    A template entry whose placeholder has no value is skipped together with its
    flag, so optional inputs can be omitted without a default in the template.
    """
    argv: list[str] = []
    for template in spec.args:
        try:
            argv.append(template.format(**values))
        except KeyError as exc:
            name = exc.args[0]
            if name in values:  # placeholder present but empty value
                raise ProcessError(f"tool '{spec.id}': empty value for '{name}'") from exc
            # Drop the flag that precedes the missing placeholder.
            if argv and argv[-1].startswith("-") and not argv[-1].startswith("--="):
                argv.pop()
    return argv


def kill_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
        )
    else:  # pragma: no cover - non-Windows path for portability
        try:
            os.killpg(os.getpgid(pid), 9)
        except ProcessLookupError:
            pass


def execute(
    spec: ToolSpec,
    values: dict[str, str],
    workspace: Path,
    extra_dirs: tuple[Path, ...] = (),
) -> ExecResult:
    """Run one tool as a subprocess. Never raises for tool-level failures."""
    started = time.monotonic()
    try:
        exe = resolve_exe(spec, extra_dirs)
        argv = build_command(exe, build_argv(spec, values))
    except ProcessError as exc:
        return ExecResult(False, str(exc), -1, 0)

    payload: bytes | None = None
    if spec.stdin:
        import json

        payload = json.dumps(values, ensure_ascii=False).encode("utf-8")
        # Literal args stay (script path, subcommand); template args come via stdin.
        argv = build_command(exe, [arg for arg in spec.args if "{" not in arg])

    workspace.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(workspace),
            stdin=subprocess.PIPE if payload else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError as exc:
        return ExecResult(False, f"launch failed: {exc}", -1, 0)

    try:
        out, _ = proc.communicate(input=payload, timeout=spec.timeout)
    except subprocess.TimeoutExpired:
        kill_tree(proc.pid)
        try:
            out, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - stubborn child
            proc.kill()
            out = b""
        elapsed = int((time.monotonic() - started) * 1000)
        text = _decode(out or b"", spec.encoding)
        return ExecResult(
            False,
            trim(f"{text}\n[timeout after {spec.timeout}s]"),
            -9,
            elapsed,
        )

    elapsed = int((time.monotonic() - started) * 1000)
    text = _decode(out or b"", spec.encoding)
    return ExecResult(proc.returncode == 0, trim(text), proc.returncode, elapsed)
