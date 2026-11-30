"""Text encoding guards.

PowerShell's Get-Content/Set-Content round-trip silently mangles UTF-8 Chinese into
mojibake. These tests make that class of damage loud instead of silent.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Rare characters that UTF-8 Chinese turns into when its bytes are read as GBK.
MOJIBAKE_MARKERS = ("锛", "銆", "鐨", "鏂", "鎶", "鑻", "浣", "涓", "鎴", "鏄")

TEXT_GLOBS = (
    "*.md",
    "docs/*.md",
    "harness/**/*.py",
    "plugins/**/*.py",
    "plugins/**/*.yaml",
    "plugins/**/*.md",
    "profiles/*.yaml",
    "tests/*.py",
    "tools/*.py",
    "config.yaml",
    "pytest.ini",
    "requirements.txt",
)


def _text_files() -> list[Path]:
    files: list[Path] = []
    for pattern in TEXT_GLOBS:
        files.extend(sorted(ROOT.glob(pattern)))
    # This module names the markers, so it cannot be checked for them.
    return [path for path in files if path.is_file() and path.name != "test_encoding.py"]


def test_text_files_are_found() -> None:
    assert len(_text_files()) > 30


@pytest.mark.parametrize("path", _text_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_file_is_decodable_utf8(path: Path) -> None:
    path.read_bytes().decode("utf-8")


@pytest.mark.parametrize("path", _text_files(), ids=lambda p: str(p.relative_to(ROOT)))
def test_file_has_no_mojibake(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    hits = [marker for marker in MOJIBAKE_MARKERS if marker in text]
    assert not hits, f"{path.name} contains mojibake markers {hits}"


def test_chinese_roundtrips_through_python() -> None:
    """The canonical write/read path used by the platform."""
    sample = "工单 WO-1 v1 已发布：抽取 EcuC 配置，覆盖率 1.0"
    assert sample.encode("utf-8").decode("utf-8") == sample


def test_every_write_text_specifies_encoding() -> None:
    """A `write_text`/`read_text` without encoding falls back to cp936 on Windows."""
    offenders: list[str] = []
    for path in list(ROOT.glob("harness/**/*.py")) + list(ROOT.glob("tools/*.py")):
        source = path.read_text(encoding="utf-8")
        for block in _call_blocks(source, ("write_text(", "read_text(")):
            if "encoding=" not in block:
                offenders.append(f"{path.name}: {block.splitlines()[0].strip()}")
    assert not offenders, "missing encoding=:\n" + "\n".join(offenders)


def _call_blocks(source: str, calls: tuple[str, ...]) -> list[str]:
    """Yield each call plus continuation lines until the parentheses balance."""
    blocks: list[str] = []
    lines = source.splitlines()
    for index, line in enumerate(lines):
        if not any(call in line for call in calls):
            continue
        chunk = [line]
        depth = line.count("(") - line.count(")")
        cursor = index
        while depth > 0 and cursor + 1 < len(lines):
            cursor += 1
            chunk.append(lines[cursor])
            depth += lines[cursor].count("(") - lines[cursor].count(")")
        blocks.append("\n".join(chunk))
    return blocks
