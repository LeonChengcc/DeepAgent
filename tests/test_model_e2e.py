"""Real-model end-to-end runs: both agents, the visibility guard and the handoff.

Work order ids are unique per test because versions accumulate by design.

Marked `model`; skipped automatically when the endpoint is unreachable.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from harness.app import HarnessApp
from harness.config import load
from harness.render import NullRenderer
from harness.registry import scan

pytestmark = pytest.mark.model

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def live_config():
    config = load(ROOT)
    if not config.model.api_key:
        pytest.skip("no api key configured")
    return config


@pytest.fixture(scope="module")
def live_registry(live_config):
    return scan(live_config.paths.plugins, live_config.paths.profiles)


def _app(live_config, live_registry, tmp_path: Path, order: str) -> HarnessApp:
    """Each run gets a fresh order id: versions accumulate across sessions by design."""
    unique = f"{order}-{uuid.uuid4().hex[:6].upper()}"
    return HarnessApp(
        live_config,
        live_registry,
        profile_id="autosar",
        work_order_id=unique,
        run_id=unique,
        workspace=tmp_path / order,
        renderer=NullRenderer(),
    )


def test_intake_asks_before_publishing(live_config, live_registry, tmp_path: Path) -> None:
    """A vague request on a fresh session must ask, not publish."""
    app = _app(live_config, live_registry, tmp_path, "WO-ASK")
    try:
        final = app.chat("把它改成 15ms")
        assert app.store.head_version(app.work_order_id) == 0
        reply = final["messages"][-1].content
        assert "?" in reply or "？" in reply
    finally:
        app.bus.close()


def test_intake_publishes_work_order_when_complete(live_config, live_registry, tmp_path: Path) -> None:
    app = _app(live_config, live_registry, tmp_path, "WO-PUB")
    try:
        app.chat(
            "目标：从 in/VCUEcuConfiguration.arxml 抽取 EcuC 配置并完成追溯签收。"
            "验收：签收门禁全部通过，追溯覆盖率 >= 0.9。硬约束：头文件不得使用浮点类型。"
        )
        assert app.store.head_version(app.work_order_id) == 1, "intake did not publish"
        order = app.store.latest(app.work_order_id)
        assert "EcuC" in order.goal
        assert order.acceptance
        assert order.inputs
    finally:
        app.bus.close()


def test_dev_run_completes_workflow_and_keeps_context_isolated(
    live_config, live_registry, tmp_path: Path
) -> None:
    app = _app(live_config, live_registry, tmp_path, "WO-DEV")
    try:
        app.chat(
            "目标：抽取 VCUEcuConfiguration.arxml 的 EcuC 配置并完成追溯签收。"
            "验收：签收门禁通过。硬约束：头文件不得用浮点类型。"
        )
        assert app.store.head_version(app.work_order_id) == 1, "intake did not publish"

        app.run_dev()
        done = app.done_steps()
        assert done == app.workflow_step_ids(), f"workflow stopped at {done}"

        events = [
            json.loads(line)
            for line in (app.workspace / "events.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        # Both agents share the workspace and its event stream; dev must dominate it.
        assert {event["agent"] for event in events} == {"intake", "dev"}
        assert sum(1 for event in events if event["agent"] == "dev") > 10
        assert [event["seq"] for event in events] == sorted(event["seq"] for event in events)
        signoff = json.loads((app.workspace / "out" / "signoff.json").read_text(encoding="utf-8"))
        assert signoff["signed_off"] is True
    finally:
        app.bus.close()


def test_resumed_run_keeps_completed_steps(live_config, live_registry, tmp_path: Path) -> None:
    """A second invocation must pick up the recorded step list, not restart."""
    app = _app(live_config, live_registry, tmp_path, "WO-RESUME")
    try:
        app.chat(
            "目标：抽取 in/VCUEcuConfiguration.arxml 的 EcuC 配置并完成追溯签收。"
            "验收：签收门禁全部通过，追溯覆盖率 >= 0.9。硬约束：头文件不得使用浮点类型。"
        )
        assert app.store.head_version(app.work_order_id) == 1, "intake did not publish"
        app.run_dev()
        first = app.done_steps()
        assert first, "no progress on the first run"
        app.run_dev()
        assert set(first) <= set(app.done_steps())
        assert app.done_steps() == app.workflow_step_ids()
    finally:
        app.bus.close()
