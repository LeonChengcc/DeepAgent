"""Drive every registered workflow through the real model, one after another."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = (
    "flow_ecuc_baseline",
    "flow_com_defs",
    "flow_receiver_swc",
    "flow_sender_swc",
    "flow_dcm_os",
)


def main() -> int:
    results = []
    for index, workflow in enumerate(WORKFLOWS, start=1):
        order = f"WO-ACC-{index:02d}"
        started = time.monotonic()
        proc = subprocess.run(
            [sys.executable, "-m", "tools.acceptance", workflow, order],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
        )
        elapsed = int(time.monotonic() - started)
        tail = [line for line in proc.stdout.splitlines() if line.startswith("RESULT")]
        results.append(
            {
                "workflow": workflow,
                "order": order,
                "code": proc.returncode,
                "seconds": elapsed,
                "result": tail[-1] if tail else "",
                "stderr": proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "",
            }
        )
        print(f"[{index}/{len(WORKFLOWS)}] {workflow} code={proc.returncode} {elapsed}s {tail[-1] if tail else ''}")
        sys.stdout.flush()

    (ROOT / "logs").mkdir(exist_ok=True)
    (ROOT / "logs" / "acceptance.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    passed = [item for item in results if item["code"] == 0]
    print(f"PASSED {len(passed)}/{len(results)}")
    return 0 if len(passed) == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
