"""REPL main loop: agent switching, work order execution and status reporting."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable

from openai import APIConnectionError, APITimeoutError
from langchain_openai.chat_models.base import OpenAIConnectionError

from . import agents
from .agents.pair import RunContext, new_run_id, stream_agent, tokens_of
from .config import RuntimeConfig, load
from .contracts import ContractError
from .events import EventBus
from .registry import Registry, scan
from .render import Renderer

COMMANDS = """
命令：
  /intake            切到对话 Agent
  /dev               切到开发 Agent
  /run               让开发 Agent 推进工作流
  /wo                显示当前工单
  /steps             显示步骤状态
  /events            显示事件文件路径
  /help              显示本帮助
  /quit              退出
"""

AGENTS_SCOPE = ("intake", "dev")


class HarnessApp:
    """Terminal application: two agents, one work order store, one event stream."""

    def __init__(
        self,
        config: RuntimeConfig,
        registry: Registry,
        *,
        profile_id: str,
        work_order_id: str,
        run_id: str | None = None,
        workspace: Path | None = None,
        renderer: Renderer | None = None,
        session: str | None = None,
    ) -> None:
        self.config = config
        self.registry = registry
        self.profile_id = profile_id
        self.work_order_id = work_order_id
        self.run_id = run_id or new_run_id()
        # A stable session id keeps LangGraph threads alive across CLI invocations.
        self.session = session or f"session/{self.work_order_id}"
        self.workspace = config.workspace(self.run_id)
        self.workspace.mkdir(parents=True, exist_ok=True)
        if workspace is not None:
            self.workspace = workspace
        self.events_path = self.workspace / "events.jsonl"
        self.bus = EventBus(self.events_path)
        self.renderer = renderer or Renderer(config.render)
        self.store = agents.workorder.WorkOrderStore(config.db_path)
        self.current = "intake"

    # ------------------------------------------------------------ context

    def context(self, checkpointer: Any = None) -> RunContext:
        return RunContext(
            config=self.config,
            registry=self.registry,
            profile_id=self.profile_id,
            work_order_id=self.work_order_id,
            workspace=self.workspace,
            bus=self.bus,
            renderer=self.renderer,
            store=self.store,
            session=self.session,
            checkpointer=checkpointer,
        )

    # --------------------------------------------------------------- turns

    def handle_command(self, line: str) -> bool:
        """Returns False when the loop should stop."""
        command = line.strip()
        if command in {"/quit", "/exit", "/q"}:
            return False
        if command == "/intake":
            self.switch("intake")
        elif command == "/dev":
            self.switch("dev")
        elif command == "/help":
            print(COMMANDS)
        elif command == "/wo":
            self.print_work_order()
        elif command == "/steps":
            self.print_steps()
        elif command == "/events":
            print(f"事件文件: {self.events_path}")
        elif command == "/run":
            self.run_dev()
        else:
            print(f"未知命令: {command}")
        return True

    def switch(self, role: str) -> None:
        if role not in AGENTS_SCOPE:
            print(f"未知 Agent: {role}")
            return
        self.current = role
        self.renderer.agent_header(role, "已切换")

    def print_work_order(self) -> None:
        try:
            order = self.store.latest(self.work_order_id)
        except agents.workorder.WorkOrderError:
            print(f"工单 {self.work_order_id} 尚未创建")
            return
        print(order.render())

    def print_steps(self) -> None:
        steps = _load_steps(self.steps_file)
        workflow = self._workflow()
        if workflow is None:
            print("尚无工作流")
            return
        for step in workflow.steps:
            mark = "✓" if step.id in steps else "·"
            print(f"  {mark} {step.id:<14} {step.tool:<16} 产物 {list(step.produces)}")

    @property
    def steps_file(self) -> Path:
        return self.workspace / "steps.json"

    def workflow_step_ids(self) -> list[str]:
        workflow = self._workflow()
        return list(workflow.step_ids) if workflow is not None else []

    def done_steps(self) -> list[str]:
        workflow = self._workflow()
        known = set(workflow.step_ids) if workflow is not None else set()
        return [step for step in _load_steps(self.steps_file) if step in known]

    def _workflow(self) -> Any:
        profile = self.registry.profile(self.profile_id)
        agent = profile.agent("dev")
        ref = agent.workflow
        if not ref:
            return None
        return self.registry.workflow(ref)

    def chat(self, text: str) -> dict[str, Any]:
        return self._run_turn("intake", {"messages": [{"role": "user", "content": text}]})

    def run_dev(self) -> None:
        order = self.store.latest(self.work_order_id)
        workflow = self._workflow()
        if workflow is None:
            print("profile 未声明工作流")
            return
        prompt = _dev_prompt(order, workflow, _load_steps(self.steps_file))
        final = self._run_turn("dev", {"messages": [{"role": "user", "content": prompt}]})
        self.report(order.ref, final)

    def _run_turn(self, role: str, inputs: dict[str, Any]) -> dict[str, Any]:
        return asyncio.run(self._aturn(role, inputs))

    async def _aturn(self, role: str, inputs: dict[str, Any]) -> dict[str, Any]:
        """One agent turn inside a single event loop with an async checkpointer.

        Transport retries cover most egress failures; if the connection still drops
        mid-run, the turn restarts from the last checkpoint instead of losing the
        whole session.
        """
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        self.renderer.agent_header(role)
        db = str(self.config.db_path)
        self.config.db_path.parent.mkdir(parents=True, exist_ok=True)
        attempts = max(1, self.config.agent.turn_retries)
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                async with AsyncSqliteSaver.from_conn_string(db) as saver:
                    context = self.context(saver)
                    if role == "intake":
                        session = context.intake()
                    else:
                        session = context.dev(
                            self.store.latest(self.work_order_id), state_file=self.steps_file
                        )
                    return await stream_agent(
                        context, session, role, inputs, list(session.all_tool_names)
                    )
            except (OpenAIConnectionError, APIConnectionError, APITimeoutError) as exc:
                last = exc
                if attempt + 1 >= attempts:
                    break
                self.renderer.emit(
                    {
                        "type": "note",
                        "message": f"连接中断，第 {attempt + 2}/{attempts} 次重试",
                    }
                )
                # Resume from the checkpoint rather than replaying the prompt.
                inputs = None
        assert last is not None
        raise last

    def report(self, label: str, final: dict[str, Any]) -> None:
        steps = _load_steps(self.steps_file)
        workflow = self._workflow()
        if workflow is None:
            summary = "无工作流"
        else:
            summary = f"{len([s for s in steps if s in workflow.step_ids])}/{len(workflow.steps)} 步"
        self.renderer.status(label, tokens_of(final), "—", summary)

    # ----------------------------------------------------------------- cli

    def repl(self, first: str | None = None) -> None:
        print(f"AutoSAR CP Agent Harness · profile {self.profile_id}")
        print(f"工单 {self.work_order_id} · 工作区 {self.workspace}")
        print(COMMANDS)
        self.renderer.agent_header("intake")
        pending: str | None = first
        while True:
            if pending is not None:
                line = pending
                pending = None
            else:
                try:
                    line = input("\n› ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    break
            if not line:
                continue
            if line.startswith("/"):
                if not self.handle_command(line):
                    break
                continue
            try:
                final = self.chat(line)
            except KeyboardInterrupt:
                print("\n已中断，状态已保存")
                continue
            except Exception as exc:  # keep the REPL alive
                self.renderer.emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
                continue
            self.report(self.work_order_id, final)
            if self.store.head_version(self.work_order_id):
                print("工单已发布，输入 /dev 切换后可 /run 推进工作流")
        self.bus.close()


def _load_steps(path: Path) -> list[str]:
    import json

    if not path.exists():
        return []
    try:
        return list(json.loads(path.read_text(encoding="utf-8")).get("done", []))
    except (ValueError, OSError):
        return []


def _dev_prompt(order: Any, workflow: Any, done: list[str]) -> str:
    pending = [step.id for step in workflow.steps if step.id not in done]
    return (
        f"{order.render()}\n\n"
        f"当前工作流 {workflow.id} 共 {len(workflow.steps)} 步。\n"
        f"已完成：{done or '无'}\n"
        f"待完成（按顺序）：{pending}\n"
        "每次只调用当前唯一暴露的工作流工具，产物缺失时修正参数后重试同一步。"
    )


def build_app(
    *,
    profile_id: str,
    work_order_id: str,
    root: Path | None = None,
    run_id: str | None = None,
    config: RuntimeConfig | None = None,
    registry: Registry | None = None,
    renderer: Renderer | None = None,
    workspace: Path | None = None,
) -> HarnessApp:
    cfg = config or load(root)
    cfg.paths.ensure()
    reg = registry or scan(cfg.paths.plugins, cfg.paths.profiles)
    if profile_id not in reg.profiles:
        raise ContractError(f"unknown profile '{profile_id}' (have {sorted(reg.profiles)})")
    problems = reg.validate_profile(reg.profile(profile_id))
    if problems:
        raise ContractError("profile has unresolved references: " + "; ".join(problems))
    return HarnessApp(
        cfg,
        reg,
        profile_id=profile_id,
        work_order_id=work_order_id,
        run_id=run_id,
        renderer=renderer,
        workspace=workspace,
    )
