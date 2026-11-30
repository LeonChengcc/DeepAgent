"""ecuc_config: extract ECUC configuration values into a canonical form."""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, local, read_xml, resolve, run, short_name, write_json

VALUE_TAGS = (
    "ECUC-NUMERICAL-PARAM-VALUE",
    "ECUC-TEXTUAL-PARAM-VALUE",
    "ECUC-BOOLEAN-PARAM-VALUE",
    "ECUC-REFERENCE-VALUE",
    "ECUC-ADD-INFO-PARAM-VALUE",
)


def _flatten(node, trail, out):
    tag = local(node.tag)
    if tag == "ECUC-CONTAINER-VALUE":
        trail = trail + [short_name(node)]
    elif tag in VALUE_TAGS:
        definition = ""
        value = ""
        for child in node:
            name = local(child.tag)
            if name == "DEFINITION-REF":
                definition = (child.text or "").strip()
            elif name.endswith("-VALUE") or name == "VALUE-REF":
                value = (child.text or "").strip()
        out.append(
            {
                "path": "/" + "/".join([part for part in trail if part]),
                "definition": definition.rsplit("/", 1)[-1],
                "value": value,
                "kind": tag,
            }
        )
        return
    for child in node:
        _flatten(child, trail, out)


def extract(input_path: str, module_filter: str) -> dict:
    target = resolve(input_path)
    if not target.exists():
        raise ToolFailure(f"input not found: {input_path}")
    files = sorted(target.rglob("*.arxml")) if target.is_dir() else [target]

    modules: dict[str, dict] = {}
    for file in files:
        root = read_xml(str(file))
        for module in (node for node in root.iter() if local(node.tag) == "ECUC-MODULE-CONFIGURATION-VALUES"):
            name = short_name(module)
            if module_filter not in ("*", "") and name != module_filter:
                continue
            entries: list[dict] = []
            _flatten(module, [name], entries)
            if not entries:
                continue
            bucket = modules.setdefault(
                name, {"module": name, "source": str(file), "parameters": [], "containers": 0}
            )
            bucket["parameters"].extend(entries)
            bucket["containers"] = len(
                [node for node in module.iter() if local(node.tag) == "ECUC-CONTAINER-VALUE"]
            )

    if not modules:
        raise ToolFailure(
            f"no ECUC-MODULE-CONFIGURATION-VALUES matched module='{module_filter}' in {input_path}"
        )

    parameter_count = sum(len(item["parameters"]) for item in modules.values())
    return {
        "ok": True,
        "input": input_path,
        "module_filter": module_filter,
        "module_count": len(modules),
        "parameter_count": parameter_count,
        "modules": [modules[name] for name in sorted(modules)],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--module", default="*")
    args = parser.parse_args()

    payload = extract(args.input, args.module)
    write_json(args.output, payload)
    emit({
        "ok": True,
        "modules": payload["module_count"],
        "parameters": payload["parameter_count"],
        "output": args.output,
    })


if __name__ == "__main__":
    run(main)
