"""Conversation agent: clarifies requirements and publishes versioned work orders."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..assembly import build_agent
from ..contracts import AgentProfile, ProfileSpec
from ..registry import Registry
from ..tools import build_general_tool, build_publish_tool
from .clarification import Clarification
from .states import state_for
from .workorder import WorkOrderStore

EventFn = Callable[[str, str, dict[str, Any]], None]


@dataclass
class IntakeAgent:
    """Chat agent plus the work order context it publishes into."""

    graph: Any
    agent: AgentProfile
    work_order_id: str
    workspace: Path
    visible: Callable[[], list[str]]
    all_tool_names: tuple[str, ...] = ()

    @property
    def thread_id(self) -> str:
        return f"intake/{self.work_order_id}"

    def thread_config(self, session: str | None = None) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": session or self.thread_id},
            "recursion_limit": 60,
        }


def build(
    *,
    registry: Registry,
    profile: ProfileSpec,
    model_spec: Any,
    store: WorkOrderStore,
    work_order_id: str,
    workspace: Path,
    session: str = "",
    on_event: EventFn | None = None,
    checkpointer: Any = None,
    cache: dict[str, Any] | None = None,
    clarification: Clarification | None = None,
) -> IntakeAgent:
    """Assemble the intake agent from the profile contract."""
    agent: AgentProfile = profile.agent("intake")
    default_workflow = agent.workflow or ""

    publish = build_publish_tool(
        store,
        lambda: (work_order_id, session or "intake"),
        default_workflow=default_workflow,
        review_rules=profile.review,
        scenarios={ref: registry.workflow(ref) for ref in profile.scenarios},
        on_review_failed=_bind_failure(on_event, agent.id),
    )
    tools: list[Any] = [publish]
    general: list[str] = [publish.name]
    if clarification and clarification.pending():
        tools.append(clarification.answer_tool())
        general.append("answer_clarification")
    for ref in agent.tools:
        spec = registry.tool(ref)
        tools.append(build_general_tool(spec, workspace, on_event=_bind(on_event, agent.id)))
        general.append(spec.id)

    def visible() -> list[str]:
        return list(general)

    graph = build_agent(
        model_spec=model_spec,
        registry=registry,
        agent=agent,
        workspace=workspace,
        tools=tools,
        visible=visible,
        system_prompt=registry.prompt(agent.prompt).read(),
        state_schema=state_for(agent.state),
        cache=cache,
        checkpointer=checkpointer,
    )
    return IntakeAgent(
        graph=graph,
        agent=agent,
        work_order_id=work_order_id,
        workspace=workspace,
        visible=visible,
        all_tool_names=tuple(general),
    )


def _bind(fn: EventFn | None, agent: str):
    if fn is None:
        return None
    return lambda kind, payload: fn(kind, agent, payload)


def _bind_failure(fn: EventFn | None, agent: str):
    """Surface a rejected draft so the terminal shows what is missing."""
    bound = _bind(fn, agent)
    if bound is None:
        return None

    def report(issues: list[str]) -> None:
        bound("note", {"message": f"工单校验未通过（{len(issues)} 项）：{'; '.join(issues)}"})

    return report
