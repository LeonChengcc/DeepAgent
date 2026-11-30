"""report_merge: merge validation, check, trace and diff products into one report."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, read_json, run, write_json

REQUIRED = ("validate", "check", "trace")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--validate", required=True)
    parser.add_argument("--check", required=True)
    parser.add_argument("--trace", required=True)
    parser.add_argument("--diff", default=None)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    inputs = {"validate": args.validate, "check": args.check, "trace": args.trace}
    if args.diff:
        inputs["diff"] = args.diff

    loaded: dict[str, dict] = {}
    for name, path in inputs.items():
        try:
            loaded[name] = read_json(path)
        except ToolFailure as exc:
            raise ToolFailure(f"missing or broken input '{name}': {exc}") from exc

    validate = loaded["validate"]
    check = loaded["check"]
    trace = loaded["trace"]

    failures: list[str] = []
    if not validate.get("ok"):
        failures.append("validation failed")
    if not check.get("ok"):
        failures.append("static check failed")
    if not trace.get("ok"):
        failures.append(f"traceability gaps: {[row['id'] for row in trace.get('rows', []) if not row.get('covered')]}")

    summary = {
        "validation_warnings": len(validate.get("findings", [])),
        "static_check_errors": int(check.get("errors", 0)),
        "static_check_warnings": int(check.get("warnings", 0)),
        "requirements": int(trace.get("requirement_count", 0)),
        "coverage": trace.get("coverage", 0),
        "added": int(loaded.get("diff", {}).get("added_count", 0)),
        "removed": int(loaded.get("diff", {}).get("removed_count", 0)),
    }
    payload = {
        "ok": not failures,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "failures": failures,
        "summary": summary,
        "inputs": inputs,
        "sections": {name: {k: v for k, v in loaded[name].items() if k != "elements"} for name in loaded},
    }
    write_json(args.output, payload)
    emit({"ok": not failures, "failures": failures, "summary": summary, "output": args.output})
    if failures:
        raise ToolFailure(f"合并报告不通过: {failures}")


if __name__ == "__main__":
    run(main)
