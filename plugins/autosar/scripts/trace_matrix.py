"""trace_matrix: build requirement -> element traceability from an index and a spec."""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _common import ToolFailure, emit, read_json, run, write_json

REQUIRED_FIELDS = ("id", "text", "expect")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", required=True)
    parser.add_argument("--spec", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    index = read_json(args.index)
    spec = read_json(args.spec)
    requirements = spec.get("requirements")
    if not isinstance(requirements, list) or not requirements:
        raise ToolFailure(f"{args.spec} has no requirements list")

    elements = index.get("elements") or []
    names = {str(item.get("name", "")) for item in elements}
    kinds = {str(item.get("kind", "")) for item in elements}

    rows: list[dict] = []
    for requirement in requirements:
        missing = [field for field in REQUIRED_FIELDS if not requirement.get(field)]
        if missing:
            raise ToolFailure(f"requirement entry missing fields {missing}: {requirement}")
        expect = requirement["expect"]
        kind = str(expect.get("kind", "")).upper()
        names_expected = [str(item) for item in expect.get("names", [])]
        found_kind = kind in kinds
        found_names = [name for name in names_expected if name in names]
        missing_names = [name for name in names_expected if name not in names]
        rows.append(
            {
                "id": requirement["id"],
                "text": requirement["text"],
                "kind": kind,
                "expected_names": names_expected,
                "found": found_names,
                "missing": missing_names,
                "kind_present": found_kind,
                "covered": found_kind and not missing_names,
            }
        )

    covered = [row for row in rows if row["covered"]]
    gaps = [row for row in rows if not row["covered"]]
    payload = {
        "ok": not gaps,
        "requirement_count": len(rows),
        "covered": len(covered),
        "gap_count": len(gaps),
        "coverage": round(len(covered) / len(rows), 4),
        "rows": rows,
        "index": args.index,
    }
    write_json(args.output, payload)
    emit(
        {
            "ok": not gaps,
            "covered": len(covered),
            "total": len(rows),
            "gaps": [row["id"] for row in gaps],
            "output": args.output,
        }
    )
    if gaps:
        raise ToolFailure(f"{len(gaps)} requirement(s) not covered: {[row['id'] for row in gaps]}")


if __name__ == "__main__":
    run(main)
