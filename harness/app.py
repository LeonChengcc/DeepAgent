"""REPL main loop: agent switching, work order execution and status reporting."""

from __future__ import annotations

import asyncio
import json
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable

from openai import APIConnectionError, APITimeoutError
from langchain_openai.chat_models.base import OpenAIConnectionError

from . import agents
from .agents.clarification import Clarification
from .agents.pair import RunContext, stream_agent, tokens_of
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
        autostart: bool = True,
    ) -> None:
        self.config = config
        self.registry = registry
        self.profile_id = profile_id
        self.work_order_id = work_order_id
        order_key = sha256(work_order_id.encode()).hexdigest()[:16]
        self.run_id = run_id or f"order-{order_key}"
        # A stable session id keeps LangGraph threads alive across CLI invocations.
        self.session = session or f"session/{self.work_order_id}"
        self.workspace = workspace or config.workspace(self.run_id)
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.events_path = self.workspace / "events.jsonl"
        self.bus = EventBus(self.events_path)
        self.renderer = renderer or Renderer(config.render)
        self.store = agents.workorder.WorkOrderStore(config.db_path)
        self.current = "intake"
        self.autostart = autostart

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
            if step.stage:
                continue
            mark = "✓" if step.id in steps else "·"
            print(f"  {mark} {step.id:<14} {step.tool:<16} 产物 {list(step.produces)}")

    def _order(self) -> agents.workorder.WorkOrder | None:
        try:
            return self.store.latest(self.work_order_id)
        except agents.workorder.WorkOrderError:
            return None

    def _execution_dir(self, order: agents.workorder.WorkOrder) -> Path:
        order_key = sha256(order.id.encode()).hexdigest()[:16]
        return self.workspace / "dev" / order_key / f"v{order.version}"

    def _dev_workspace(self, order: agents.workorder.WorkOrder) -> Path:
        return self._execution_dir(order) / "artifacts"

    @property
    def steps_file(self) -> Path:
        order = self._order()
        directory = self._execution_dir(order) if order else self.workspace
        return directory / "steps.json"

    def workflow_step_ids(self) -> list[str]:
        workflow = self._workflow()
        return list(workflow.step_ids) if workflow is not None else []

    def done_steps(self) -> list[str]:
        workflow = self._workflow()
        known = set(workflow.step_ids) if workflow is not None else set()
        return [step for step in _load_steps(self.steps_file) if step in known]

    def _workflow(self, order: agents.workorder.WorkOrder | None = None) -> Any:
        profile = self.registry.profile(self.profile_id)
        agent = profile.agent("dev")
        order = order or self._order()
        ref = (order.workflow if order else "") or agent.workflow
        if not ref:
            return None
        return self.registry.workflow(ref)

    def chat(self, text: str) -> dict[str, Any]:
        """One intake turn. Returns the final state plus whether it published."""
        before = self.store.head_version(self.work_order_id)
        order = self._order()
        clarification = Clarification(self._execution_dir(order)) if order and order.workflow else None
        pending = clarification is not None and clarification.pending()
        if pending:
            request = clarification.read()
            text = (
                f"开发澄清（{order.ref}）：{request['question']}\n"
                f"依据：{request['evidence']}\n"
                f"工程师当前消息：{text}"
            )
        final = self._run_turn("intake", {"messages": [{"role": "user", "content": text}]})
        final["_published"] = self.store.head_version(self.work_order_id) > before
        final["_resumed"] = bool(pending and not clarification.pending() and not final["_published"])
        return final

    def converse(self, text: str, autostart: bool | None = None) -> dict[str, Any]:
        """Run Intake, then start or resume development after a committed handoff."""
        final = self.chat(text)
        hand_off = self.autostart if autostart is None else autostart
        if not hand_off or not (final.get("_published") or final.get("_resumed")):
            return final
        if self.done_steps() == self.workflow_step_ids():
            return final
        self.renderer.emit(
            {
                "type": "note",
                "message": f"移交工单 {self.work_order_id} 给开发 Agent",
            }
        )
        self.run_dev()
        return final

    def run_dev(self) -> None:
        order = self.store.latest(self.work_order_id)
        workflow = self._workflow(order)
        if workflow is None:
            print("profile 未声明工作流")
            return
        workspace = self._dev_workspace(order)
        state_file = self._execution_dir(order) / "steps.json"
        done = _load_steps(state_file)
        if done == list(workflow.step_ids):
            return
        workspace.mkdir(parents=True, exist_ok=True)
        clarification = Clarification(state_file.parent)
        if order.workflow and clarification.pending():
            self._show_clarification(clarification)
            return
        missing = [key for key in workflow.input_keys if not (self.workspace / order.inputs[key]).is_file()]
        if missing:
            paths = ", ".join(order.inputs[key] for key in missing)
            clarification.request("请确认输入文件的位置，或将文件补到工单约定的路径。", f"未找到输入：{paths}")
            self._show_clarification(clarification)
            return
        prompt = _dev_prompt(order, workflow, done)
        if order.workflow and (request := clarification.read()).get("answer"):
            prompt += f"\n工程师已确认：{request['question']} 答复：{request['answer']}"
        final = self._run_turn("dev", {"messages": [{"role": "user", "content": prompt}]}, order)
        self.report(order.ref, final)
        if self.done_steps() == self.workflow_step_ids():
            print(f"产物目录 {workspace / 'out'}")
        if order.workflow and clarification.pending():
            self._show_clarification(clarification)

    def _show_clarification(self, clarification: Clarification) -> None:
        request = clarification.read()
        self.renderer.emit({"type": "note", "message": f"开发等待澄清：{request['question']} {request['evidence']}"})

    def _run_turn(self, role: str, inputs: dict[str, Any], order: agents.workorder.WorkOrder | None = None) -> dict[str, Any]:
        return asyncio.run(self._aturn(role, inputs, order))

    async def _aturn(self, role: str, inputs: dict[str, Any], order: agents.workorder.WorkOrder | None = None) -> dict[str, Any]:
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
                        active = self._order()
                        clarification = Clarification(self._execution_dir(active)) if active and active.workflow else None
                        session = context.intake(clarification)
                    else:
                        order = order or self.store.latest(self.work_order_id)
                        state_dir = self._execution_dir(order)
                        session = context.dev(
                            order, state_file=state_dir / "steps.json", workspace=self._dev_workspace(order)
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
            summary = f"{len([s for s in steps if s in workflow.step_ids])}/{len(workflow.step_ids)} 步"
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
                final = self.converse(line, autostart=self.autostart)
            except KeyboardInterrupt:
                print("\n已中断，状态已保存")
                continue
            except Exception as exc:  # keep the REPL alive
                self.renderer.emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
                continue
            self.report(self.work_order_id, final)
            if final.get("_published") and not self.autostart:
                print("工单已发布，输入 /run 推进工作流")
            elif (final.get("_published") or final.get("_resumed")) and self.done_steps() != self.workflow_step_ids():
                print("工作流未跑完，输入 /run 继续")
        self.bus.close()


def _load_steps(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        return list(json.loads(path.read_text(encoding="utf-8")).get("done", []))
    except (ValueError, OSError):
        return []


def _dev_prompt(order: Any, workflow: Any, done: list[str]) -> str:
    pending = [step for step in workflow.step_ids if step not in done]
    return (
        f"{order.render()}\n\n"
        f"当前工作流 {workflow.id} 共 {len(workflow.step_ids)} 步。\n"
        f"已完成：{done or '无'}\n"
        f"待完成（按顺序）：{pending}\n"
        "使用当前开放的工具推进；有阶段操作时自行安排操作，准备好产物后调用阶段验收工具。"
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
    autostart: bool = True,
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
        autostart=autostart,
    )
