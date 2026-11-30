"""Compile one .exe launcher per bundled tool script."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BIN = ROOT / "bin"
SCRIPTS = ROOT / "scripts"

TOOLS = [
    "seed_workspace",
    "arxml_validate",
    "arxml_index",
    "arxml_query",
    "ecuc_config",
    "codegen",
    "static_check",
    "trace_matrix",
    "arxml_diff",
    "report_merge",
    "signoff_check",
]

GCC_CANDIDATES = (
    r"C:\msys64\ucrt64\bin\gcc.exe",
    r"C:\msys64\mingw64\bin\gcc.exe",
    "gcc",
)


def find_gcc() -> str:
    for candidate in GCC_CANDIDATES:
        if candidate == "gcc" or Path(candidate).exists():
            return candidate
    raise SystemExit("gcc not found; install MSYS2 or set GCC")


def build() -> list[Path]:
    gcc = find_gcc()
    BIN.mkdir(parents=True, exist_ok=True)
    python = sys.executable.replace("\\", "\\\\")
    built: list[Path] = []
    for tool in TOOLS:
        script = SCRIPTS / f"{tool}.py"
        if not script.exists():
            print(f"skip {tool}: no script")
            continue
        out = BIN / f"{tool}.exe"
        cmd = [
            gcc,
            "-O2",
            "-o",
            str(out),
            str(ROOT / "launcher.c"),
            f'-DHARNESS_PYTHON_PATH="{python}"',
            f'-DHARNESS_SCRIPT_PATH="{str(script).replace(chr(92), chr(92) * 2)}"',
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise SystemExit(f"gcc failed for {tool}: {result.stderr}")
        built.append(out)
        print(f"built {out.name} ({out.stat().st_size} bytes)")
    return built


if __name__ == "__main__":
    build()
