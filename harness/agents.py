from dataclasses import dataclass, field
from uuid import uuid4

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemPermission
from langchain.agents.middleware import AgentMiddleware, AgentState
from langchain.messages import HumanMessage, ToolMessage
from langchain_core.tools import ToolException, tool
from pydantic import ValidationError


@dataclass(frozen=True)
class RunContext:
    work_order_id: str
    baseline: tuple[str, str, str]


@dataclass
class AgentConfig:
    agent_id: str
    model: str
    system_prompt: str
    tools: list[str]
    skills: list[str] = field(default_factory=list)
    memory: list[str] = field(default_factory=list)
    permissions: list[dict] = field(default_factory=list)
    interrupt_on: dict = field(default_factory=dict)
    context_schema: str = "work_order"


def assemble(spec, backend, registry, middleware, checkpointer, model=None):
    native = {"ls", "glob", "grep", "read_file", "write_todos"}
    unknown = set(spec.tools) - registry.keys() - native
    if unknown:
        raise ValueError(f"未知工具: {sorted(unknown)}")
    return create_deep_agent(
        model=spec.model if model is None else model,
        name=spec.agent_id, system_prompt=spec.system_prompt,
        backend=backend, tools=[registry[name] for name in spec.tools if name in registry],
        skills=spec.skills, memory=spec.memory,
        permissions=[FilesystemPermission(**rule) for rule in spec.permissions],
        interrupt_on=spec.interrupt_on, middleware=middleware, subagents=[],
        context_schema={"work_order": RunContext}[spec.context_schema],
        checkpointer=checkpointer,
    )


class WorkState(AgentState):
    work_version: int


class Boundary(AgentMiddleware):
    state_schema = WorkState

    def __init__(self, context, orders, allowed, policy=None, memory=None):
        self.context = context
        self.orders = orders
        self.allowed = set(allowed)
        self.policy = policy
        self.memory = memory

    def before_model(self, state, runtime):
        if self.policy is None:
            return None
        order = self.orders.latest(self.context.work_order_id)
        if order.version == state.get("work_version"):
            return None
        return {
            "work_version": order.version,
            "messages": [HumanMessage(
                id=f"harness-order-{uuid4().hex}",
                content=f"当前生效工单。按最新版本重新规划。\n{order.model_dump_json()}\n"
                        f"同基线已验证经验: {self.memory.lessons()}",
            )],
        }

    def wrap_model_call(self, request, handler):
        visible = [item for item in request.tools if getattr(item, "name", None) in self.allowed]
        return handler(request.override(tools=visible))

    def wrap_tool_call(self, request, handler):
        name = request.tool_call["name"]

        def deny(reason):
            return ToolMessage(content=reason, tool_call_id=request.tool_call["id"], status="error")

        if name not in self.allowed:
            return deny(f"工具未授权: {name}")
        if self.policy is None:
            return handler(request)

        with self.orders.transaction() as db:
            latest = self.orders.latest(self.context.work_order_id, db)
            if latest.version != request.state.get("work_version"):
                return deny(f"工单已更新为 v{latest.version}，等待最新工单后重新规划。")
            if name == "write_source":
                args = request.tool_call["args"]
                try:
                    self.policy.check_write(args["file_path"], args["content"])
                except ValueError as exc:
                    return deny(str(exc))
                return handler(request)
            if name == "request_delivery":
                if request.tool_call["args"]["version"] != latest.version:
                    return deny(f"只能为当前工单 v{latest.version} 申请交付")
                return handler(request)

        # Fixed, trusted diagnostics run outside the order transaction so intake can revise.
        return handler(request)


def intake_tool(orders, context):
    @tool
    def publish_work_order(expected_version: int, requirement: str, inputs: list[str],
                           acceptance: list[str], confirmed: bool, change_summary: str = "") -> str:
        """Publish the engineer-confirmed full work order. Use expected_version=0 to create."""
        if not confirmed:
            raise ToolException("请先由工程师确认需求、输入和验收标准")
        try:
            return orders.publish(context.work_order_id, context.baseline, expected_version,
                                  requirement=requirement, inputs=inputs, acceptance=acceptance,
                                  change_summary=change_summary).model_dump_json()
        except (ValueError, ValidationError) as exc:
            raise ToolException(str(exc)) from exc

    publish_work_order.handle_tool_error = True
    return publish_work_order


def dev_tools(policy, completed):
    @tool
    def write_source(file_path: str, content: str) -> str:
        """Replace an allowed source file with the supplied complete UTF-8 content."""
        return policy.write(file_path, content)

    @tool
    def request_delivery(version: int) -> str:
        """Declare development complete for this version and request independent verification."""
        completed.append(version)
        return "交付申请已记录，等待独立门禁。"

    return {item.name: item for item in (write_source, request_delivery)}


def filesystem(root):
    return FilesystemBackend(root_dir=root, virtual_mode=True)
