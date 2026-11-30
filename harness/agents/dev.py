"""Development agent: drives the workflow with hard step constraints."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable

from ..assembly import build_agent
from ..contracts import AgentProfile, ProfileSpec, WorkflowSpec
from ..registry import Registry
from ..tools import StepTracker, build_tools_for_agent
from .clarification import Clarification
from .states import state_for
from .workorder import WorkOrder

EventFn = Callable[[str, str, dict[str, Any]], None]


@dataclass
class DevSession:
    """One development run: graph, workflow tracker and the workspace it writes into."""

    graph: Any
    tracker: StepTracker | None
    workflow: WorkflowSpec | None
    agent: AgentProfile
    workspace: Path
    work_order: WorkOrder
    visible: Callable[[], list[str]]
    all_tool_names: tuple[str, ...] = ()

    @property
    def thread_id(self) -> str:
        return f"dev/{self.work_order.id}/v{self.work_order.version}"

    def thread_config(self, session: str | None = None) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": session or self.thread_id},
            "recursion_limit": 90,
        }

    @property
    def finished(self) -> bool:
        return self.tracker is None or self.tracker.finished

    def progress(self) -> tuple[int, int]:
        if self.tracker is None:
            return 0, 0
        return self.tracker.position()


def build(
    *,
    registry: Registry,
    profile: ProfileSpec,
    model_spec: Any,
    work_order: WorkOrder,
    workspace: Path,
    on_event: EventFn | None = None,
    checkpointer: Any = None,
    workflow_ref: str | None = None,
    cache: dict[str, Any] | None = None,
    state_file: Path | None = None,
    input_root: Path | None = None,
) -> DevSession:
    """Assemble the dev agent; step tools come from the workflow, not from `tools`."""
    agent: AgentProfile = profile.agent("dev")

    workflow: WorkflowSpec | None = None
    ref = workflow_ref or work_order.workflow or agent.workflow
    if ref:
        workflow = registry.workflow(ref)
        if workflow.input_keys:
            root = input_root or workspace
            bound = {key: str((root / work_order.inputs[key]).resolve()) for key in workflow.input_keys}
            workflow = replace(workflow, steps=tuple(
                replace(step, args={
                    key: bound[value.removeprefix("$inputs.")]
                    if isinstance(value, str) and value.startswith("$inputs.") else value
                    for key, value in step.args.items()
                })
                for step in workflow.steps
            ))

    if workflow and any(step.stage for step in workflow.steps):
        agent = replace(agent, tools=())
    clarification = Clarification(state_file.parent if state_file else workspace) if work_order.workflow else None
    tracker = StepTracker(workflow=workflow, state_file=state_file) if workflow else None
    if tracker and clarification:
        tracker.paused = clarification.pending
    tools, general, _ = build_tools_for_agent(
        registry=registry,
        agent=agent,
        workflow=workflow,
        tracker=tracker,
        workspace=workspace,
        on_event=_bind(on_event, agent.id),
    )
    if clarification:
        tools.append(clarification.request_tool())
        general.append("request_clarification")

    def visible() -> list[str]:
        from ..tools import visible_tools

        if clarification and (clarification.pending() or (tracker and tracker.finished)):
            return []
        return visible_tools(workflow, tracker, general)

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
    return DevSession(
        graph=graph,
        tracker=tracker,
        workflow=workflow,
        agent=agent,
        workspace=workspace,
        work_order=work_order,
        visible=visible,
        all_tool_names=tuple(tool.name for tool in tools),
    )


def _bind(fn: EventFn | None, agent: str):
    if fn is None:
        return None
    return lambda kind, payload: fn(kind, agent, payload)
