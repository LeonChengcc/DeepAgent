"""arxml_query: filter an index by element kind and name pattern."""

from __future__ import annotations

import argparse
import fnmatch
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, read_json, run, write_json

MAX_ROWS = 5000


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", required=True)
    parser.add_argument("--kind", required=True)
    parser.add_argument("--name", default="*")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    index = read_json(args.index)
    elements = index.get("elements")
    if not isinstance(elements, list):
        raise ToolFailure(f"{args.index} is not an index produced by arxml_index")

    kind = args.kind.upper()
    rows = [
        item
        for item in elements
        if str(item.get("kind", "")).upper() == kind
        and fnmatch.fnmatch(str(item.get("name", "")), args.name)
    ]
    references = [
        item for item in index.get("references", []) or [] if item.get("target") in {r["path"] for r in rows}
    ]
    payload = {
        "ok": True,
        "kind": kind,
        "pattern": args.name,
        "count": len(rows),
        "truncated": len(rows) > MAX_ROWS,
        "rows": rows[:MAX_ROWS],
        "incoming_references": references[:MAX_ROWS],
        "source_index": args.index,
    }
    write_json(args.output, payload)
    emit({"ok": True, "kind": kind, "count": len(rows), "output": args.output})


if __name__ == "__main__":
    run(main)
