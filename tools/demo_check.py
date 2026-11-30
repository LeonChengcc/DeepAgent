"""Deterministic demo checks standing in for vendor toolchain executables."""
from pathlib import Path
import re
import sys

source = Path("src/Demo.c").read_text(encoding="utf-8")
if sys.argv[1] == "build":
    ok = bool(re.search(r"unsigned int Demo_GetPeriodMs\(void\)\s*\{\s*return 20U;\s*\}", source))
else:
    ok = all(len(line) <= 100 for line in source.splitlines())
print("PASS" if ok else "ERROR: demo acceptance check failed")
raise SystemExit(0 if ok else 1)
