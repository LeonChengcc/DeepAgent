"""Shared test fixtures."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("PYTHONUTF8", "1")


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def plugins_dir(root: Path) -> Path:
    return root / "plugins"


@pytest.fixture(scope="session")
def autosar_dir(plugins_dir: Path) -> Path:
    return plugins_dir / "autosar"


@pytest.fixture()
def registry(plugins_dir: Path, root: Path):
    from harness.registry import scan

    return scan(plugins_dir, root / "profiles")


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    path = tmp_path / "ws"
    path.mkdir()
    return path


@pytest.fixture(scope="session")
def real_arxml(autosar_dir: Path) -> Path:
    """A small real ARXML that contains ECUC configuration values."""
    candidate = autosar_dir / "data" / "real" / "autosar-configurator" / "Data__instance__Adc_Template.arxml"
    if not candidate.exists():
        pytest.skip("real arxml fixtures missing")
    return candidate


@pytest.fixture(scope="session")
def real_arxml_large(autosar_dir: Path) -> Path:
    candidate = (
        autosar_dir
        / "data"
        / "real"
        / "autosar-configurator"
        / "Example__instance__VCUEcuConfiguration.arxml"
    )
    if not candidate.exists():
        pytest.skip("real arxml fixtures missing")
    return candidate
