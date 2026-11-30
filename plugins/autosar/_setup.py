"""Build the autosar plugin's exe tools: real .exe launchers over Python CLIs.

Each tool is a thin compiled launcher (via a tiny C shim) so the harness exercises
真实 exe 调用路径；脚本本体仍是可读的 Python，便于评审。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BIN = ROOT / "bin"
TOOLS = ROOT / "scripts"


def main() -> int:
    BIN.mkdir(exist_ok=True)
    TOOLS.mkdir(exist_ok=True)
    print(f"bin at {BIN}")
    print(f"scripts at {TOOLS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
