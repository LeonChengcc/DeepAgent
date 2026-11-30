"""signoff_check: final gate over the merged report."""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, read_json, run, write_json

MIN_COVERAGE = 0.9


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--min-coverage", type=float, default=MIN_COVERAGE)
    args = parser.parse_args()

    report = read_json(args.report)
    gates: list[dict] = []

    def gate(name: str, passed: bool, detail: str) -> None:
        gates.append({"gate": name, "passed": passed, "detail": detail})

    gate("report-ok", bool(report.get("ok")), "merged report status")
    summary = report.get("summary") or {}
    coverage = float(summary.get("coverage", 0) or 0)
    gate("coverage", coverage >= args.min_coverage, f"{coverage} >= {args.min_coverage}")
    gate("static-errors", int(summary.get("static_check_errors", 0)) == 0, "static check errors")
    gate("no-regression", int(summary.get("removed", 0)) == 0, "no element removed vs baseline")

    failed = [item for item in gates if not item["passed"]]
    payload = {
        "ok": not failed,
        "gates": gates,
        "failed": [item["gate"] for item in failed],
        "report": args.report,
        "signed_off": not failed,
    }
    write_json(args.output, payload)
    emit({"ok": not failed, "failed": [item["gate"] for item in failed], "output": args.output})
    if failed:
        raise ToolFailure(f"签收门禁未通过: {[item['gate'] for item in failed]}")


if __name__ == "__main__":
    run(main)
