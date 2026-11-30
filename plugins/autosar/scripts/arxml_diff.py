"""arxml_diff: compare two indexes and report added / removed / changed elements."""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, read_json, run, write_json


def _key(item: dict) -> tuple[str, str]:
    return str(item.get("kind", "")), str(item.get("name", ""))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    left = read_json(args.baseline)
    right = read_json(args.candidate)
    for name, payload in ((args.baseline, left), (args.candidate, right)):
        if not isinstance(payload.get("elements"), list):
            raise ToolFailure(f"{name} is not an index produced by arxml_index")

    left_map = {_key(item): item for item in left["elements"]}
    right_map = {_key(item): item for item in right["elements"]}
    added = [right_map[key] for key in sorted(right_map.keys() - left_map.keys())]
    removed = [left_map[key] for key in sorted(left_map.keys() - right_map.keys())]
    common = left_map.keys() & right_map.keys()
    moved = [
        {"kind": key[0], "name": key[1], "from": left_map[key]["path"], "to": right_map[key]["path"]}
        for key in sorted(common)
        if left_map[key].get("path") != right_map[key].get("path")
    ]

    left_refs = {str(item.get("target", "")) for item in left.get("references", []) or []}
    right_refs = {str(item.get("target", "")) for item in right.get("references", []) or []}
    dangling = sorted(left_refs - right_refs)

    payload = {
        "ok": True,
        "baseline": args.baseline,
        "candidate": args.candidate,
        "added_count": len(added),
        "removed_count": len(removed),
        "moved_count": len(moved),
        "dangling_reference_count": len(dangling),
        "added": added[:200],
        "removed": removed[:200],
        "moved": moved[:200],
        "dangling_references": dangling[:200],
    }
    write_json(args.output, payload)
    emit(
        {
            "ok": True,
            "added": len(added),
            "removed": len(removed),
            "dangling": len(dangling),
            "output": args.output,
        }
    )


if __name__ == "__main__":
    run(main)
