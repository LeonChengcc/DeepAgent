"""Work order review: defective drafts must not reach the dev agent."""

from __future__ import annotations

import pytest

from harness.contracts import ReviewRules
from harness.review import Draft, format_issues, review


@pytest.fixture()
def rules() -> ReviewRules:
    return ReviewRules(
        goal_min_chars=10,
        goal_forbidden=("改一下", "弄好"),
        acceptance_min_items=1,
        acceptance_min_chars=4,
        acceptance_markers=("签收", "覆盖率", ">="),
        require_inputs=True,
        input_suffixes=(".arxml",),
        require_goal_mentions_input=True,
        ask_hint="请补齐。",
    )


def _good() -> Draft:
    return Draft(
        goal="抽取 VCUEcuConfiguration.arxml 的 EcuC 配置并完成追溯签收",
        acceptance=("签收门禁全部通过",),
        inputs={"arxml": "in/VCUEcuConfiguration.arxml"},
    )


def test_good_draft_passes(rules: ReviewRules) -> None:
    assert review(_good(), rules) == []


def test_empty_goal_rejected(rules: ReviewRules) -> None:
    issues = review(Draft(goal="   ", acceptance=("签收通过",), inputs={"a": "in/a.arxml"}), rules)
    assert any("目标为空" in item for item in issues)


def test_short_goal_rejected(rules: ReviewRules) -> None:
    issues = review(
        Draft(goal="抽配置", acceptance=("签收通过",), inputs={"a": "in/a.arxml"}), rules
    )
    assert any("太笼统" in item for item in issues)


def test_vague_goal_rejected(rules: ReviewRules) -> None:
    issues = review(
        Draft(
            goal="把配置改一下顺便弄好，输入 a.arxml",
            acceptance=("签收通过",),
            inputs={"a": "in/a.arxml"},
        ),
        rules,
    )
    assert any("含糊表述" in item for item in issues)


def test_missing_acceptance_rejected(rules: ReviewRules) -> None:
    issues = review(
        Draft(goal="抽取 a.arxml 的配置并签收", acceptance=(), inputs={"a": "in/a.arxml"}), rules
    )
    assert any("缺少验收条件" in item for item in issues)


def test_short_acceptance_rejected(rules: ReviewRules) -> None:
    issues = review(
        Draft(goal="抽取 a.arxml 的配置并签收", acceptance=("好",), inputs={"a": "in/a.arxml"}),
        rules,
    )
    assert any("验收条件太短" in item for item in issues)


def test_unjudgeable_acceptance_rejected(rules: ReviewRules) -> None:
    issues = review(
        Draft(
            goal="抽取 a.arxml 的配置并签收",
            acceptance=("做得好一点",),
            inputs={"a": "in/a.arxml"},
        ),
        rules,
    )
    assert any("不可判定" in item for item in issues)


def test_missing_inputs_rejected(rules: ReviewRules) -> None:
    issues = review(Draft(goal="抽取 a.arxml 的配置并签收", acceptance=("签收通过",)), rules)
    assert any("缺少输入文件" in item for item in issues)


def test_wrong_input_suffix_rejected(rules: ReviewRules) -> None:
    issues = review(
        Draft(
            goal="抽取 a.txt 的配置并签收",
            acceptance=("签收通过",),
            inputs={"a": "in/a.txt"},
        ),
        rules,
    )
    assert any("不像目标文件" in item for item in issues)


def test_empty_input_value_rejected(rules: ReviewRules) -> None:
    issues = review(
        Draft(goal="抽取 a.arxml 的配置并签收", acceptance=("签收通过",), inputs={"a": ""}),
        rules,
    )
    assert any("路径为空" in item for item in issues)


def test_goal_must_mention_input(rules: ReviewRules) -> None:
    issues = review(
        Draft(
            goal="抽取某份配置并完成追溯签收",
            acceptance=("签收通过",),
            inputs={"arxml": "in/VCUEcuConfiguration.arxml"},
        ),
        rules,
    )
    assert any("没有提到输入文件" in item for item in issues)


def test_all_defects_reported_at_once(rules: ReviewRules) -> None:
    """The engineer should get the full list, not one issue per round trip."""
    issues = review(Draft(goal="弄好", acceptance=("好",)), rules)
    assert len(issues) >= 3


def test_rules_can_disable_input_requirement() -> None:
    relaxed = ReviewRules(require_inputs=False, require_goal_mentions_input=False)
    draft = Draft(goal="抽取 EcuC 配置并完成追溯签收", acceptance=("签收通过",))
    assert review(draft, relaxed) == []


def test_rules_can_skip_marker_check() -> None:
    relaxed = ReviewRules(
        acceptance_markers=(),
        acceptance_min_chars=2,
        require_inputs=False,
        require_goal_mentions_input=False,
    )
    draft = Draft(goal="抽取 EcuC 配置并完成追溯签收", acceptance=("做得好",))
    assert review(draft, relaxed) == []


def test_format_issues_lists_every_item(rules: ReviewRules) -> None:
    message = format_issues(["缺目标", "缺输入"], rules)
    assert "缺目标" in message
    assert "缺输入" in message
    assert "请补齐。" in message
    assert message.count("\n") >= 3


def test_format_issues_on_clean_draft(rules: ReviewRules) -> None:
    assert format_issues([], rules) == "工单校验通过"


def test_empty_constraint_rejected(rules: ReviewRules) -> None:
    draft = Draft(
        goal="抽取 a.arxml 的配置并签收",
        acceptance=("签收通过",),
        inputs={"a": "in/a.arxml"},
        constraints=("  ",),
    )
    assert any("约束条目为空" in item for item in review(draft, rules))
