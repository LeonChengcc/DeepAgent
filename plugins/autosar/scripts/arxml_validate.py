"""arxml_validate: structural validation of an ARXML file."""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, read_xml, run, short_name, walk, write_json

ELEMENT_KINDS = (
    "APPLICATION-SW-COMPONENT-TYPE",
    "SENDER-RECEIVER-INTERFACE",
    "CLIENT-SERVER-INTERFACE",
    "ECUC-MODULE-CONFIGURATION-VALUES",
    "ECUC-CONTAINER-VALUE",
    "SHORT-NAME",
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    root = read_xml(args.input)
    findings: list[dict] = []
    if root.tag.rsplit("}", 1)[-1] != "AUTOSAR":
        findings.append({"level": "error", "rule": "ROOT", "message": "root element is not AUTOSAR"})

    packages = [node for node in walk(root, "AR-PACKAGE")]
    if not packages:
        findings.append({"level": "error", "rule": "PKG", "message": "no AR-PACKAGE found"})

    unnamed: list[str] = []
    duplicate: set[str] = set()
    seen: set[str] = set()
    counts: dict[str, int] = {}
    for kind in ELEMENT_KINDS:
        counts[kind] = 0
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in counts:
            counts[tag] += 1
        if tag in {
            "APPLICATION-SW-COMPONENT-TYPE",
            "SENDER-RECEIVER-INTERFACE",
            "CLIENT-SERVER-INTERFACE",
            "ECUC-MODULE-CONFIGURATION-VALUES",
        }:
            name = short_name(node)
            if not name:
                unnamed.append(tag)
            elif name in seen:
                duplicate.add(name)
            else:
                seen.add(name)

    if unnamed:
        findings.append(
            {
                "level": "warning",
                "rule": "SHORT-NAME",
                "message": f"{len(unnamed)} elements without SHORT-NAME",
                "kinds": sorted(set(unnamed)),
            }
        )
    if duplicate:
        findings.append(
            {
                "level": "warning",
                "rule": "UNIQUE-NAME",
                "message": f"duplicate short names: {sorted(duplicate)[:5]}",
            }
        )
    if not any(node.tag.endswith("AR-PACKAGES") for node in root.iter()):
        findings.append({"level": "warning", "rule": "PKGS", "message": "missing AR-PACKAGES"})

    errors = [item for item in findings if item["level"] == "error"]
    payload = {
        "file": args.input,
        "ok": not errors,
        "counts": counts,
        "packages": len(packages),
        "findings": findings,
        "strict": bool(args.strict),
    }
    write_json(args.output, payload)
    if errors and args.strict:
        raise ToolFailure(f"validation failed with {len(errors)} error(s)")
    emit({"ok": True, "errors": len(errors), "warnings": len(findings) - len(errors), "output": args.output})


if __name__ == "__main__":
    run(main)
