"""Work order review: reject defective drafts before they reach the dev agent.

Rules live in the profile so a plugin can tighten them without touching the
platform. A draft that fails review is not published; the intake agent gets the
issues back and asks the engineer to fill the gaps.
"""

from __future__ import annotations

from dataclasses import dataclass

from .contracts import ReviewRules


@dataclass(frozen=True)
class Draft:
    """A work order as proposed, before it becomes a version."""

    goal: str
    acceptance: tuple[str, ...] = ()
    inputs: dict[str, str] | None = None
    constraints: tuple[str, ...] = ()


def review(draft: Draft, rules: ReviewRules) -> list[str]:
    """Return every defect in the draft. An empty list means it may be published."""
    issues: list[str] = []

    goal = draft.goal.strip()
    if not goal:
        issues.append("目标为空")
    elif len(goal) < rules.goal_min_chars:
        issues.append(f"目标太笼统（{len(goal)} 字，至少 {rules.goal_min_chars} 字）")
    elif any(word and word in goal for word in rules.goal_forbidden):
        matched = [word for word in rules.goal_forbidden if word and word in goal]
        issues.append(f"目标含含糊表述 {matched}，请说清要产出什么")

    acceptance = [item.strip() for item in draft.acceptance if item.strip()]
    if len(acceptance) < rules.acceptance_min_items:
        issues.append(f"缺少验收条件（至少 {rules.acceptance_min_items} 条）")
    for item in acceptance:
        if len(item) < rules.acceptance_min_chars:
            issues.append(f"验收条件太短：'{item}'")
        elif rules.acceptance_markers and not any(
            marker in item for marker in rules.acceptance_markers
        ):
            issues.append(
                f"验收条件不可判定：'{item}'（需含 {list(rules.acceptance_markers)} 之一）"
            )

    inputs = {key.strip(): str(value).strip() for key, value in (draft.inputs or {}).items()}
    inputs = {key: value for key, value in inputs.items() if key or value}
    if rules.require_inputs and not inputs:
        issues.append("缺少输入文件")
    for key, value in inputs.items():
        if not key:
            issues.append("输入项的键为空")
        if not value:
            issues.append(f"输入 '{key}' 的路径为空")
        elif rules.input_suffixes and not value.lower().endswith(rules.input_suffixes):
            issues.append(
                f"输入 '{key}' 不像目标文件：'{value}'（期望结尾 {list(rules.input_suffixes)}）"
            )
    if rules.require_goal_mentions_input:
        for key, value in inputs.items():
            stem = value.replace("\\", "/").rsplit("/", 1)[-1]
            if stem and stem not in goal:
                issues.append(f"目标没有提到输入文件 '{stem}'，开发 Agent 无法确认用哪份数据")

    for item in draft.constraints:
        if not str(item).strip():
            issues.append("约束条目为空")

    return issues


def format_issues(issues: list[str], rules: ReviewRules) -> str:
    """A message the intake agent can act on, listing what to ask the engineer."""
    if not issues:
        return "工单校验通过"
    lines = ["工单校验未通过，暂不发布，请向工程师补充："]
    lines += [f"{index}. {item}" for index, item in enumerate(issues, start=1)]
    if rules.ask_hint:
        lines.append(rules.ask_hint)
    return "\n".join(lines)
