"""Accept the submitted ECUC configuration and headers against the work-order ARXML."""

from __future__ import annotations

import argparse
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from _common import ToolFailure, emit, read_json, run, write_json
from arxml_validate import inspect_arxml
from codegen import generate
from ecuc_config import extract
from static_check import check_headers


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    validation = inspect_arxml(args.input)
    if not validation["ok"]:
        raise ToolFailure(f"ARXML validation failed: {validation['findings']}")
    config = read_json(args.config)
    if config != extract(args.input, "*"):
        raise ToolFailure("config.json differs from the configuration extracted from the work-order input")

    manifest = read_json(args.manifest)
    header_dir = Path(args.manifest).parent / "gen"
    with TemporaryDirectory(dir=header_dir.parent) as temp:
        expected = generate(args.config, str(Path(temp) / "codegen.json"))
        headers = [
            str(header_dir / Path(header).name) for header in expected["headers"]
        ]
        if manifest != {**expected, "headers": headers}:
            raise ToolFailure("codegen.json does not match the submitted configuration and header paths")
        for actual, reference in zip(headers, expected["headers"], strict=True):
            if Path(actual).read_bytes() != Path(reference).read_bytes():
                raise ToolFailure(f"generated header differs from expected output: {actual}")

    report = check_headers(args.manifest, headers)
    if not report["ok"]:
        raise ToolFailure(f"header static check failed: {report['findings']}")
    write_json(args.output, {
        **report,
        "input": args.input,
        "input_sha256": sha256(Path(args.input).read_bytes()).hexdigest(),
        "validation": validation,
    })
    emit({"ok": True, "output": args.output})


if __name__ == "__main__":
    run(main)
