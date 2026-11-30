from argparse import ArgumentParser
from contextlib import closing, contextmanager
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.sqlite import SqliteStore
from langgraph.types import Command
import yaml

from .agents import AgentConfig, Boundary, RunContext, assemble, dev_tools, filesystem, intake_tool
from .execution import DeliveryGate, Exe
from .policy import Policy
from .state import Memory, Orders


def yaml_at(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def key(data):
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@contextmanager
def lease(path):
    with closing(sqlite3.connect(path, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise ValueError("该工作区或对话线程已有运行中的会话") from exc
            raise
        yield


class Harness:
    def __init__(self, config, baseline_key, order_id, state_dir=None):
        self.project = config.resolve().parent
        data = yaml_at(config)
        all_baselines = data["baselines"]
        selected = all_baselines[baseline_key]
        self.root = (self.project / selected["workspace"]).resolve(strict=True)
        roots = [(self.project / item["workspace"]).resolve(strict=True) for item in all_baselines.values()]
        for index, root in enumerate(roots):
            if any(root.is_relative_to(other) or other.is_relative_to(root) for other in roots[:index]):
                raise ValueError("不同基线的工作区必须独立且不可嵌套")
        self.context = RunContext(order_id, (selected["repo_id"], selected["platform"], selected["baseline_id"]))
        identities = {(b["repo_id"], b["platform"], b["baseline_id"]) for b in all_baselines.values()}
        if len(identities) != len(all_baselines):
            raise ValueError("基线命名空间重复")
        self.state = (state_dir or self.project / data["state_dir"]).resolve()
        if any(self.state.is_relative_to(root) for root in roots):
            raise ValueError("状态和日志目录必须与基线工作区分离")
        for field in ("policy", "executables"):
            path = (self.project / selected[field]).resolve(strict=True)
            if any(path.is_relative_to(root) for root in roots):
                raise ValueError(f"{field} 必须与基线工作区分离")
        self.state.mkdir(parents=True, exist_ok=True)
        self.logs = self.state / "logs" / key(asdict(self.context))
        self.logs.mkdir(parents=True, exist_ok=True)
        self.intake_root = self.state / "intake"
        self.intake_root.mkdir(exist_ok=True)
        self.policy = Policy(self.root, yaml_at(self.project / selected["policy"]))
        tools = yaml_at(self.project / selected["executables"])
        self.executables = {}
        for name, spec in tools["commands"].items():
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
                raise ValueError(f"非法工具名: {name}")
            self.executables[name] = Exe(name, spec, self.root, self.logs, self.project)
        self.diagnostics = {name: self.executables[name].as_tool() for name in tools["diagnostics"]}
        self.gate = DeliveryGate(self.policy, [self.executables[name] for name in tools["gate"]])
        self.specs = {role: AgentConfig(**spec) for role, spec in data["agents"].items()}
        self.orders = Orders(self.state / "orders.db")

    def run(self, role, text=None, decision=None, model=None, attempts=3):
        context = self.context
        spec = self.specs[role]
        thread = key([role, spec.agent_id, asdict(context)])
        cfg = {"configurable": {"thread_id": thread}, "recursion_limit": 80}
        lock = key(str(self.root).casefold()) if role == "dev" else thread
        with (lease(self.state / f"lease-{lock}.db"),
              SqliteSaver.from_conn_string(str(self.state / "checkpoint.db")) as saver,
              SqliteStore.from_conn_string(str(self.state / "memory.db")) as store):
            memory = Memory(store, context.baseline, context.work_order_id, thread)
            previous = self.orders.latest(context.work_order_id)
            if previous and previous.baseline != context.baseline:
                raise ValueError("该工单属于其他基线")
            if role == "dev" and previous is None:
                raise ValueError("请先提交已确认的工单")
            completed = []
            if role == "intake":
                root = self.intake_root
                publish = intake_tool(self.orders, context)
                registry = {publish.name: publish}
                boundary = Boundary(context, self.orders, spec.tools)
            else:
                root = self.root
                registry = {**self.diagnostics, **dev_tools(self.policy, completed)}
                boundary = Boundary(context, self.orders, spec.tools, self.policy, memory)
            agent = assemble(spec, filesystem(root), registry, [boundary], saver, model)

            if role == "dev":
                initial_item = store.get(memory.order, "initial-worktree")
                if initial_item is None:
                    initial = self.policy.snapshot()
                    store.put(memory.order, "initial-worktree", {"files": initial})
                else:
                    initial = initial_item.value["files"]
            pending = agent.get_state(cfg).interrupts
            if pending and decision is None:
                return {"status": "approval_required", "interrupts": [item.value for item in pending]}
            if decision and not pending:
                raise ValueError("当前线程没有待审批操作")
            if decision:
                if len(pending) != 1:
                    raise ValueError("MVP 一次处理一个中断批次")
                action = {"type": decision}
                if decision == "reject":
                    action["message"] = "工程师拒绝执行"
                payload = Command(resume={pending[0].id: {
                    "decisions": [action for _ in pending[0].value["action_requests"]]
                }})
            else:
                if role == "intake" and previous:
                    text = f"{text}\n当前已发布工单供澄清参考: {previous.model_dump_json()}"
                payload = {"messages": [{"role": "user", "content": text or "继续处理当前工单。"}]}

            for _ in range(attempts):
                completed.clear()
                result = agent.invoke(payload, config=cfg, context=context)
                if result.get("__interrupt__"):
                    return {"status": "approval_required",
                            "interrupts": [item.value for item in result["__interrupt__"]]}
                message = result["messages"][-1].text
                if role == "intake":
                    order = self.orders.latest(context.work_order_id)
                    return {"status": "intake", "message": message,
                            "order": order.model_dump(mode="json") if order else None}

                current = self.orders.latest(context.work_order_id)
                seen = agent.get_state(cfg).values.get("work_version")
                if current.version != seen:
                    issues = [f"工单已更新为 v{current.version}，请重新规划。"]
                elif current.version not in completed:
                    return {"status": "development_pending", "message": message}
                else:
                    issues, reports, snapshot = self.gate.verify(initial)
                    if not issues:
                        with self.orders.transaction() as db:
                            latest = self.orders.latest(context.work_order_id, db)
                            if current.version != latest.version:
                                issues.append(f"门禁期间工单已更新为 v{latest.version}。")
                            elif snapshot != self.policy.snapshot():
                                issues.append("签发前工作区发生变化。")
                            else:
                                evidence = memory.record_delivery(current, self.policy.digest(snapshot), reports)
                                return {"status": "delivered", "evidence": evidence}
                payload = {"messages": [{"role": "user", "content": "交付未通过，请修复并重新申请。\n" +
                                         "\n".join(issues)}]}
            return {"status": "gate_failed", "issues": issues}


def main():
    parser = ArgumentParser(description="AUTOSAR CP Agent Harness")
    parser.add_argument("role", choices=["intake", "dev"])
    parser.add_argument("--config", type=Path, default=Path("harness.yaml"))
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--order", required=True)
    parser.add_argument("--message")
    parser.add_argument("--decision", choices=["approve", "reject"])
    args = parser.parse_args()
    if args.role == "intake" and not (args.message or args.decision):
        parser.error("intake 需要 --message 或 --decision")
    try:
        result = Harness(args.config, args.baseline, args.order).run(args.role, args.message, args.decision)
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["status"] == "gate_failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
