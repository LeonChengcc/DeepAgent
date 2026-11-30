"""Dual-agent composition: shared storage, isolated threads, one run directory."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .. import agents
from ..config import RuntimeConfig
from ..events import EventBus
from ..registry import Registry
from ..render import Renderer
from ..streaming import StreamTranslator, run_stream
from .clarification import Clarification
from .workorder import WorkOrder, WorkOrderStore

EventFn = Callable[[str, str, dict[str, Any]], None]


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


@dataclass
class RunContext:
    """Shared plumbing for both agents of one workspace."""

    config: RuntimeConfig
    registry: Registry
    profile_id: str
    work_order_id: str
    workspace: Path
    bus: EventBus
    renderer: Renderer
    store: WorkOrderStore
    cache: dict[str, Any] = field(default_factory=dict)
    checkpointer: Any = None
    session: str = ""
    _translator: StreamTranslator | None = field(default=None, repr=False)

    @property
    def profile(self) -> Any:
        return self.registry.profile(self.profile_id)

    def emit(self, kind: str, agent: str, payload: dict[str, Any]) -> None:
        try:
            event = self.bus.emit(kind, agent, **payload)
        except (OSError, ValueError):
            return
        try:
            self.renderer.emit(event)
        except Exception:  # rendering must never break a run
            pass

    def intake(self, clarification: Clarification | None = None) -> agents.intake.IntakeAgent:
        return agents.intake.build(
            registry=self.registry,
            profile=self.profile,
            model_spec=self.config.model,
            store=self.store,
            work_order_id=self.work_order_id,
            workspace=self.workspace,
            session=self.session,
            on_event=self.emit,
            checkpointer=self.checkpointer,
            cache=self.cache,
            clarification=clarification,
        )

    def dev(
        self,
        work_order: WorkOrder,
        workflow_ref: str | None = None,
        state_file: Path | None = None,
        workspace: Path | None = None,
    ) -> agents.dev.DevSession:
        return agents.dev.build(
            registry=self.registry,
            profile=self.profile,
            model_spec=self.config.model,
            work_order=work_order,
            workspace=workspace or self.workspace,
            input_root=self.workspace,
            on_event=self.emit,
            checkpointer=self.checkpointer,
            workflow_ref=workflow_ref,
            cache=self.cache,
            state_file=state_file,
        )

    def translator(self, agent: str) -> StreamTranslator:
        return StreamTranslator(agent, self.emit)


async def stream_agent(
    context: RunContext,
    session: Any,
    agent_name: str,
    inputs: dict[str, Any] | None,
    tool_names: list[str] | None = None,
) -> dict[str, Any]:
    """Run one agent turn, translating the graph stream into harness events."""
    translator = context.translator(agent_name)
    translator.own_tools(tool_names or [])
    try:
        final = await run_stream(
            session.graph, inputs, session.thread_config(), translator
        )
    finally:
        context.renderer.flush()
    return final


def tokens_of(state: dict[str, Any]) -> tuple[int, int]:
    """Sum usage metadata across the conversation for the status line."""
    total_in = total_out = 0
    for message in state.get("messages", []) or []:
        usage = getattr(message, "usage_metadata", None)
        if isinstance(usage, dict):
            total_in += int(usage.get("input_tokens", 0) or 0)
            total_out += int(usage.get("output_tokens", 0) or 0)
    return total_in, total_out
