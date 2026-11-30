"""static_check: structural rules over generated headers and extracted config."""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, read_json, run, write_json

FORBIDDEN = (
    (
        re.compile(r"\b\d+\.\d+[fFlL]?\b|\b(float|double)\b"),
        "CFG-001",
        "configuration headers must not use floating point",
    ),
    (re.compile(r"\bstatic\b"), "CFG-002", "configuration headers must not declare static storage"),
    (re.compile(r"#include\s*<(stdio\.h|stdlib\.h)>"), "CFG-003", "header must not pull in libc headers"),
)

MAX_LINE = 120


def check_headers(manifest_path: str, headers: list[str]) -> dict:
    if not isinstance(headers, list) or not headers:
        raise ToolFailure(f"{manifest_path} lists no headers; run codegen first")

    findings: list[dict] = []
    checked = 0
    for header in headers:
        path = header if os.path.isabs(header) else os.path.join(os.getcwd(), header)
        if not os.path.exists(path):
            findings.append({"level": "error", "rule": "CFG-000", "file": header, "message": "missing header"})
            continue
        checked += 1
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
        if "#ifndef" not in text or "#define" not in text:
            findings.append(
                {"level": "error", "rule": "CFG-004", "file": header, "message": "missing include guard"}
            )
        for pattern, rule, message in FORBIDDEN:
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                findings.append(
                    {"level": "error", "rule": rule, "file": header, "line": line, "message": message}
                )
        for index, line in enumerate(text.splitlines(), start=1):
            if len(line) > MAX_LINE:
                findings.append(
                    {
                        "level": "warning",
                        "rule": "CFG-010",
                        "file": header,
                        "line": index,
                        "message": f"line exceeds {MAX_LINE} chars",
                    }
                )
        if not re.search(r"#define\s+\w+", text):
            findings.append(
                {"level": "warning", "rule": "CFG-011", "file": header, "message": "header defines no macro"}
            )

    errors = [item for item in findings if item["level"] == "error"]
    return {
        "ok": not errors,
        "checked": checked,
        "errors": len(errors),
        "warnings": len(findings) - len(errors),
        "findings": findings,
        "manifest": manifest_path,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--fail-on", default="error")
    args = parser.parse_args()

    manifest = read_json(args.manifest)
    payload = check_headers(args.manifest, manifest.get("headers"))
    write_json(args.output, payload)
    emit({"ok": payload["ok"], "checked": payload["checked"], "errors": payload["errors"], "output": args.output})
    if payload["errors"] and args.fail_on == "error":
        raise ToolFailure(f"static_check found {payload['errors']} error(s); see {args.output}")


if __name__ == "__main__":
    run(main)
