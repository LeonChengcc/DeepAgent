"""Shared helpers for the autosar plugin's CLI tools."""

from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"a": "http://autosar.org/schema/r4.0"}


class ToolFailure(RuntimeError):
    """Reported as a non-zero exit with a readable message."""


def workspace() -> Path:
    return Path.cwd()


def resolve(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (workspace() / path)


def read_json(value: str) -> dict:
    path = resolve(value)
    if not path.exists():
        raise ToolFailure(f"input not found: {value}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ToolFailure(f"input is not valid JSON: {value}: {exc}") from exc


def write_json(value: str, payload: dict) -> Path:
    path = resolve(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def read_xml(value: str) -> ET.Element:
    path = resolve(value)
    if not path.exists():
        raise ToolFailure(f"arxml not found: {value}")
    try:
        return ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ToolFailure(f"arxml is not well-formed: {value}: {exc}") from exc


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def walk(element: ET.Element, wanted: str):
    for node in element.iter():
        if local(node.tag) == wanted:
            yield node


def short_name(element: ET.Element) -> str:
    for child in element:
        if local(child.tag) == "SHORT-NAME":
            return (child.text or "").strip()
    return ""


def run(main) -> None:
    try:
        main()
    except ToolFailure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
    except Exception as exc:  # noqa: BLE001 - tools must always explain failures
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(3)


def emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def gui() -> bool:
    return os.environ.get("HARNESS_TOOL_QUIET") == "1"
