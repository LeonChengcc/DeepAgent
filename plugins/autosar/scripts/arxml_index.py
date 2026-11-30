"""arxml_index: flat index of ARXML elements and cross references."""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, local, read_xml, resolve, run, short_name, write_json

TRACKED = (
    "APPLICATION-SW-COMPONENT-TYPE",
    "SENDER-RECEIVER-INTERFACE",
    "CLIENT-SERVER-INTERFACE",
    "VARIABLE-DATA-PROTOTYPE",
    "R-PORT-PROTOTYPE",
    "P-PORT-PROTOTYPE",
    "ECUC-MODULE-CONFIGURATION-VALUES",
    "ECUC-CONTAINER-VALUE",
    "MODE-DECLARATION-GROUP-PROTOTYPE",
    "CONSTANT-SPECIFICATION",
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    target = resolve(args.input)
    if not target.exists():
        raise ToolFailure(f"input not found: {args.input}")
    files = sorted(target.rglob("*.arxml")) if target.is_dir() else [target]
    if not files:
        raise ToolFailure(f"no .arxml under {args.input}")

    elements: list[dict] = []
    references: list[dict] = []
    per_file: list[dict] = []
    for file in files:
        root = read_xml(str(file))
        package_stack: list[str] = []
        count = 0
        for node in root.iter():
            tag = local(node.tag)
            if tag == "AR-PACKAGE":
                name = short_name(node)
                package_stack.append(name)
                continue
            if tag in TRACKED:
                name = short_name(node)
                path = "/" + "/".join([p for p in package_stack if p] + [name])
                elements.append(
                    {
                        "kind": tag,
                        "name": name,
                        "path": path,
                        "source": str(file),
                    }
                )
                count += 1
            for child in node:
                child_tag = local(child.tag)
                if child_tag.endswith("-REF") and (child.text or "").strip():
                    references.append(
                        {
                            "kind": child_tag,
                            "target": (child.text or "").strip(),
                            "owner": local(node.tag),
                            "source": str(file),
                        }
                    )
        per_file.append({"file": str(file), "elements": count})
        package_stack.clear()

    kinds: dict[str, int] = {}
    for item in elements:
        kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1

    duplicated = sorted(
        {item["name"] for item in elements if [e["name"] for e in elements].count(item["name"]) > 1}
    )
    payload = {
        "ok": True,
        "inputs": [str(item) for item in files],
        "element_count": len(elements),
        "reference_count": len(references),
        "kinds": kinds,
        "duplicated_names": duplicated[:50],
        "files": per_file,
        "elements": elements,
        "references": references,
    }
    write_json(args.output, payload)
    emit({"ok": True, "elements": len(elements), "references": len(references), "output": args.output})


if __name__ == "__main__":
    run(main)
