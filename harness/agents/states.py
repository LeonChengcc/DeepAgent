"""Two context shapes: conversation (intake) and work order (dev)."""

from __future__ import annotations

from typing import Annotated, Any

from langchain.agents.middleware import AgentState
from langgraph.channels import EphemeralValue


def _merge_list(left: list[Any] | None, right: list[Any] | None) -> list[Any]:
    """Union reducer: order-preserving, duplicate-free."""
    merged: list[Any] = []
    seen: set[str] = set()
    for item in list(left or []) + list(right or []):
        key = str(item)
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def _merge_dict(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    return {**(left or {}), **(right or {})}


class IntakeState(AgentState):
    """Conversation agent: chat history plus the active work order id."""

    work_order_id: str
    work_order_version: int


class DevState(AgentState):
    """Development agent: work order plus step progress, no chat history field."""

    work_order_id: str
    work_order_version: int
    work_goal: str
    steps_done: Annotated[list[str], _merge_list]
    files: Annotated[dict[str, str], _merge_dict]
    current_step: Annotated[str | None, EphemeralValue]


STATE_BY_NAME = {
    "conversation": IntakeState,
    "workorder": DevState,
}


def state_for(name: str) -> type[AgentState]:
    try:
        return STATE_BY_NAME[name]
    except KeyError as exc:
        raise ValueError(f"unknown state schema '{name}'") from exc
