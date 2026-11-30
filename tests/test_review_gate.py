"""Review wiring: a rejected draft must not publish and must reach the model."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.agents.workorder import WorkOrderStore
from harness.contracts import ReviewRules
from harness.tools import build_publish_tool


@pytest.fixture()
def store(tmp_path: Path) -> WorkOrderStore:
    return WorkOrderStore(tmp_path / "o.db")


def _tool(store: WorkOrderStore, rules: ReviewRules, captured: list[list[str]] | None = None):
    return build_publish_tool(
        store,
        lambda: ("WO-1", "test"),
        review_rules=rules,
        on_review_failed=(captured.append if captured is not None else None),
    )


def test_rejected_draft_does_not_publish(store: WorkOrderStore) -> None:
    rules = ReviewRules(require_inputs=True, input_suffixes=(".arxml",))
    result = _tool(store, rules).invoke(
        {"goal": "抽取 EcuC 配置并完成签收", "acceptance": ["签收通过"], "inputs": {}}
    )
    assert result["ok"] is False
    assert result["next"] == "ask_engineer"
    assert "缺少输入文件" in result["log"]
    assert store.head_version("WO-1") == 0


def test_rejected_draft_reports_issues(store: WorkOrderStore) -> None:
    captured: list[list[str]] = []
    rules = ReviewRules(require_inputs=True)
    _tool(store, rules, captured).invoke(
        {"goal": "抽取 EcuC 配置并完成签收", "acceptance": ["签收通过"], "inputs": {}}
    )
    assert captured and captured[0] == ["缺少输入文件"]


def test_valid_draft_publishes(store: WorkOrderStore) -> None:
    rules = ReviewRules(require_inputs=True, input_suffixes=(".arxml",))
    result = _tool(store, rules).invoke(
        {
            "goal": "抽取 a.arxml 的配置并完成追溯签收",
            "acceptance": ["签收门禁通过"],
            "inputs": {"arxml": "in/a.arxml"},
        }
    )
    assert result["ok"] is True
    assert store.head_version("WO-1") == 1


def test_wrong_suffix_blocks_publish(store: WorkOrderStore) -> None:
    rules = ReviewRules(require_inputs=True, input_suffixes=(".arxml",))
    result = _tool(store, rules).invoke(
        {
            "goal": "抽取 a.txt 的配置并完成签收",
            "acceptance": ["签收通过"],
            "inputs": {"arxml": "in/a.txt"},
        }
    )
    assert result["ok"] is False
    assert "不像目标文件" in result["log"]


def test_no_rules_means_no_gate(store: WorkOrderStore) -> None:
    result = build_publish_tool(store, lambda: ("WO-1", "t")).invoke(
        {"goal": "x", "acceptance": []}
    )
    assert result["ok"] is True


def test_retry_after_fix_succeeds(store: WorkOrderStore) -> None:
    """The agent is expected to ask, then call again with the gap filled."""
    rules = ReviewRules(require_inputs=True, input_suffixes=(".arxml",))
    tool = _tool(store, rules)
    first = tool.invoke({"goal": "抽取 EcuC 配置并完成签收", "acceptance": ["签收通过"], "inputs": {}})
    assert first["ok"] is False
    second = tool.invoke(
        {
            "goal": "抽取 a.arxml 的配置并完成签收",
            "acceptance": ["签收通过"],
            "inputs": {"arxml": "in/a.arxml"},
        }
    )
    assert second["ok"] is True
    assert store.head_version("WO-1") == 1


def test_publish_failure_still_surfaces(store: WorkOrderStore) -> None:
    """A store error must come back as ok=false, not raise."""
    rules = ReviewRules(require_inputs=False, require_goal_mentions_input=False)
    tool = _tool(store, rules)
    tool.invoke({"goal": "抽取 EcuC 配置并完成签收", "acceptance": ["签收通过"]})
    conflict = tool.invoke(
        {"goal": "抽取 EcuC 配置并完成签收", "acceptance": ["签收通过"], "expected_version": 9}
    )
    assert conflict["ok"] is False
    assert "发布失败" in conflict["log"]
