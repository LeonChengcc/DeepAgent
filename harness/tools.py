"""Tool construction, workflow visibility guard and produce verification."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from langchain_core.tools import StructuredTool

from . import process
from .contracts import ContractError, StepSpec, ToolSpec, WorkflowSpec

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

BUILTIN_TOOLS = {"run_python"}
"""Tools the platform provides directly; profiles may reference them without a plugin YAML."""


@dataclass
class StepTracker:
    """Authoritative record of workflow progress plus a state file for resume."""

    workflow: WorkflowSpec
    state_file: Path | None = None
    max_attempts: int = 6
    done: list[str] = field(default_factory=list)
    attempts: dict[str, int] = field(default_factory=dict)
    paused: Callable[[], bool] = field(default=lambda: False, repr=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        if self.state_file is not None and self.state_file.exists():
            try:
                data = json.loads(self.state_file.read_text(encoding="utf-8"))
                known = set(self.workflow.step_ids)
                self.done = [s for s in data.get("done", []) if s in known]
                self.attempts = {str(k): int(v) for k, v in data.get("attempts", {}).items()}
            except (json.JSONDecodeError, OSError, ValueError):
                self.done = []

    # ----------------------------------------------------------- queries

    @property
    def next_step(self) -> StepSpec | None:
        for step in self.workflow.steps:
            if not step.stage and step.id not in self.done:
                return step
        return None

    @property
    def finished(self) -> bool:
        return self.next_step is None

    @property
    def exhausted(self) -> bool:
        """The current step burned its retry budget; the run must stop."""
        current = self.next_step
        if current is None:
            return False
        return self.attempts.get(current.id, 0) >= self.max_attempts

    def position(self) -> tuple[int, int]:
        return len(self.done), len(self.workflow.step_ids)

    def is_current(self, step_id: str) -> bool:
        current = self.next_step
        return current is not None and current.id == step_id

    def missing_produces(self, step: StepSpec, workspace: Path) -> list[str]:
        return [item for item in step.produces if not (workspace / item).exists()]

    # ----------------------------------------------------------- writes

    def record_attempt(self, step_id: str) -> int:
        with self._lock:
            self.attempts[step_id] = self.attempts.get(step_id, 0) + 1
            self._persist()
            return self.attempts[step_id]

    def complete(self, step_id: str) -> None:
        with self._lock:
            if step_id not in self.done:
                self.done.append(step_id)
            self._persist()

    def _persist(self) -> None:
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {"workflow": self.workflow.id, "done": self.done, "attempts": self.attempts}
        self.state_file.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def visible_step(workflow: WorkflowSpec, tracker: StepTracker) -> StepSpec | None:
    """Only the next unfinished step may be exposed; completed steps disappear."""
    return tracker.next_step


def visible_tools(
    workflow: WorkflowSpec | None,
    tracker: StepTracker | None,
    general: list[str],
) -> list[str]:
    """Expose the current gate and its stage operations alongside general tools."""
    names = list(general)
    if workflow is not None and tracker is not None:
        step = visible_step(workflow, tracker)
        if step is not None:
            names.extend(item.id for item in workflow.steps if item.stage == step.id)
            names.append(step.id)
    return names


def guard_message(workflow: WorkflowSpec, tracker: StepTracker, step_id: str) -> str:
    current = tracker.next_step
    if current is None:
        return "工作流已全部完成，本步骤工具不再可用。请汇总产物并交付。"
    if step_id in tracker.done:
        return f"步骤 '{step_id}' 已完成，不能回退。下一步是 '{current.id}'。"
    return (
        f"越界：第 {current.id} 步尚未完成，"
        f"当前只允许调用工具 '{current.id}'。请先完成它。"
    )


def _verify_and_record(
    step: StepSpec,
    tracker: StepTracker,
    workspace: Path,
    result: dict[str, Any],
) -> dict[str, Any]:
    """Returning ok requires both process success and real files on disk."""
    if not result.get("ok"):
        return result
    missing = tracker.missing_produces(step, workspace)
    if missing:
        attempts = tracker.record_attempt(step.id)
        return {
            "ok": False,
            "log": f"产物缺失: {missing}（第 {attempts} 次尝试）。请检查输出路径后重试。",
            "missing": missing,
        }
    tracker.complete(step.id)
    done, total = tracker.position()
    return {**result, "step": step.id, "progress": f"{done}/{total}"}


def _run_spec(
    spec: ToolSpec,
    values: dict[str, Any],
    workspace: Path,
    extra_dirs: tuple[Path, ...],
) -> dict[str, Any]:
    """Validate arguments, resolve paths, run the tool.

    A bad argument (unknown name, wrong type) is a tool-level failure the model can
    correct on the next call, so it is returned rather than raised.
    """
    try:
        coerced = spec.coerce(values)
    except ContractError as exc:
        return {"ok": False, "log": str(exc), "returncode": -1, "ms": 0}
    kinds = {item.name: item.type for item in spec.inputs}
    resolved = {
        name: _absolutize(value, workspace) if kinds.get(name) == "path" else value
        for name, value in coerced.items()
    }
    out = process.execute(spec, resolved, workspace, extra_dirs)
    return out.as_dict()


def _absolutize(value: str, workspace: Path) -> str:
    """Resolve a declared path input against the workspace, never the harness cwd."""
    if not value:
        return value
    candidate = Path(value)
    if candidate.is_absolute():
        return str(candidate)
    return str((workspace / candidate).resolve())


def build_step_tool(
    spec: ToolSpec,
    step: StepSpec,
    tracker: StepTracker,
    workspace: Path,
    extra_dirs: tuple[Path, ...] = (),
    on_event: Callable[[str, dict[str, Any]], None] | None = None,
) -> StructuredTool:
    """Apply the workflow guard, fixed arguments and completion checks.

    The tool is named after the step, not after the exe: one workflow may use the
    same exe twice (e.g. index/baseline_index) and each occurrence must be
    distinguishable both to the model and to the visibility guard.
    """

    def run(**kwargs: Any) -> dict[str, Any]:
        if tracker.paused():
            return {"ok": False, "log": "等待工程师澄清，本轮执行已暂停。"}
        if not tracker.is_current(step.stage or step.id):
            message = (
                f"操作 {step.id} 仅在阶段 {step.stage} 可用。"
                if step.stage else guard_message(tracker.workflow, tracker, step.id)
            )
            if on_event:
                on_event("error", {"message": message, "step": step.id})
            return {"ok": False, "log": message, "blocked": True}

        # Hard constraint: step-level args win over whatever the model proposed.
        merged = {**kwargs, **step.args}
        forced = sorted(set(step.args))
        if on_event:
            on_event(
                "tool_call",
                {"tool": spec.id, "args": merged, "step": step.id, "forced": forced},
            )
        result = _run_spec(spec, merged, workspace, extra_dirs)
        if not step.stage:
            if not result.get("ok"):
                used = tracker.record_attempt(step.id)
                result["attempts"] = used
                result["exhausted"] = tracker.exhausted
            result = _verify_and_record(step, tracker, workspace, result)
        if on_event:
            on_event(
                "tool_result",
                {
                    "tool": spec.id,
                    "ok": bool(result.get("ok")),
                    "ms": result.get("ms", 0),
                    "log": result.get("log", ""),
                    "step": step.id,
                },
            )
            if result.get("ok") and not step.stage:
                on_event("step_done", {"step": step.id, "progress": result.get("progress")})
        return result

    schema = spec.json_schema()
    if step.stage or any(item.stage == step.id for item in tracker.workflow.steps):
        for name in step.args:
            schema["properties"].pop(name)
        if "required" in schema:
            schema["required"] = [name for name in schema["required"] if name not in step.args]
    return StructuredTool.from_function(
        func=run,
        name=step.id,
        description=f"{spec.desc}（工作流步骤 {step.id}，底层工具 {spec.id}）",
        args_schema=schema,
    )


def build_general_tool(
    spec: ToolSpec,
    workspace: Path,
    extra_dirs: tuple[Path, ...] = (),
    on_event: Callable[[str, dict[str, Any]], None] | None = None,
) -> StructuredTool:
    """Ordinary tool: no workflow ordering, still produce-agnostic."""

    def run(**kwargs: Any) -> dict[str, Any]:
        if on_event:
            on_event("tool_call", {"tool": spec.id, "args": kwargs})
        result = _run_spec(spec, kwargs, workspace, extra_dirs)
        if on_event:
            on_event(
                "tool_result",
                {
                    "tool": spec.id,
                    "ok": bool(result.get("ok")),
                    "ms": result.get("ms", 0),
                    "log": result.get("log", ""),
                },
            )
        return result

    return StructuredTool.from_function(
        func=run,
        name=spec.id,
        description=spec.desc,
        args_schema=spec.json_schema(),
    )


# --------------------------------------------------------------- run_python

_SANDBOX_HEADER = """
import builtins as _b
_ALLOWED = {allowed!r}
for _name in [n for n in _b.__dict__ if n not in _ALLOWED and not n.startswith("__")]:
    try:
        del _b.__dict__[_name]
    except (KeyError, AttributeError):
        pass
_b.__dict__['__import__'] = None
"""

_SANDBOX_FOOTER = """
_out = open({out_path!r}, "w", encoding="utf-8")
try:
    _out.write(repr(result))
finally:
    _out.close()
"""


def run_python(
    code: str,
    workspace: Path,
    allowed_builtins: tuple[str, ...] = (),
    timeout: int = 30,
) -> dict[str, Any]:
    """Execute a snippet without imports in a subprocess.

    The sandbox cannot import, so the result is handed back through a temp file
    instead of json/print.
    """
    allowed = allowed_builtins or (
        "len", "range", "sum", "min", "max", "sorted", "float", "int", "str",
        "list", "dict", "set", "tuple", "bool", "enumerate", "zip", "abs", "round",
        "print", "open", "Exception", "repr",
    )
    result_file = (workspace / f".result-{uuid.uuid4().hex[:8]}.txt").resolve()
    script = (
        _SANDBOX_HEADER.format(allowed=list(allowed))
        + "\nresult = None\n"
        + code
        + "\n"
        + _SANDBOX_FOOTER.format(out_path=str(result_file))
    )
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    started = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", script],
            cwd=str(workspace),
            capture_output=True,
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "log": f"run_python 超时 {timeout}s", "result": None}
    out = proc.stdout.decode("utf-8", errors="replace")
    err = proc.stderr.decode("utf-8", errors="replace")
    ok = proc.returncode == 0
    payload: Any = None
    if result_file.exists():
        payload = result_file.read_text(encoding="utf-8").strip()
        result_file.unlink(missing_ok=True)
        if not ok:
            payload = None
    log = (out if ok else f"{out}\n{err}").strip()[:4000]
    if not ok and "TimeoutExpired" in log:
        return {"ok": False, "log": log, "result": None}
    return {"ok": ok, "log": log, "result": payload, "ms": int((time.monotonic() - started) * 1000)}


def build_run_python_tool(workspace: Path, timeout: int = 30) -> StructuredTool:
    """Meta tool for ad-hoc data work; capability lives in data, not in the tool list."""

    def run(code: str) -> dict[str, Any]:
        return run_python(code, workspace, timeout=timeout)

    return StructuredTool.from_function(
        func=run,
        name="run_python",
        description=(
            "在受控沙箱中执行 Python 片段处理数据，结果赋给变量 result，"
            "禁止 import，仅允许白名单内建函数。"
        ),
        args_schema={
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Python 代码，最后把结果赋给 result"},
            },
            "required": ["code"],
            "additionalProperties": False,
        },
    )


def build_publish_tool(
    store: Any,
    get_context: Callable[[], tuple[str, str]],
    default_workflow: str = "",
    review_rules: Any = None,
    on_review_failed: Callable[[list[str]], None] | None = None,
    scenarios: dict[str, WorkflowSpec] | None = None,
) -> StructuredTool:
    """intake -> dev handoff: reviews the draft, then writes a versioned work order."""

    def run(
        goal: str,
        acceptance: list[str],
        inputs: dict[str, str] | None = None,
        constraints: list[str] | None = None,
        expected_version: int = 0,
        scenario: str = "",
    ) -> dict[str, Any]:
        from .review import Draft, format_issues, review

        work_order_id, source = get_context()
        draft = Draft(
            goal=goal,
            acceptance=tuple(acceptance or ()),
            inputs=inputs or {},
            constraints=tuple(constraints or ()),
        )
        issues = review(draft, review_rules) if review_rules is not None else []
        if scenarios:
            if scenario not in scenarios:
                issues.append("请选择适用场景：" + "、".join(scenarios))
            else:
                for key in scenarios[scenario].input_keys:
                    if not draft.inputs.get(key, "").strip():
                        issues.append(f"缺少场景输入 '{key}'")
        if issues:
            if on_review_failed:
                on_review_failed(issues)
            return {
                "ok": False,
                "log": format_issues(issues, review_rules) if review_rules else "\n".join(issues),
                "issues": issues,
                "next": "ask_engineer",
            }
        try:
            order = store.publish(
                work_order_id=work_order_id,
                goal=goal,
                acceptance=list(acceptance),
                inputs=dict(inputs or {}),
                constraints=list(constraints or []),
                expected_version=int(expected_version),
                source=source,
                workflow=scenario if scenarios else default_workflow,
            )
        except Exception as exc:  # surfaced to the model, not raised
            return {"ok": False, "log": f"发布失败: {exc}"}
        return {
            "ok": True,
            "log": f"工单 {order.ref} 已发布",
            "work_order": order.to_dict(),
        }

    description = (
        "把工程师确认后的完整需求发布为工单，产生只增不改的新版本。"
        "首次发布 expected_version=0，修订时传入当前版本号。"
    )
    if review_rules is not None:
        description += (
            " 发布前会校验目标、输入、验收是否齐备；返回 ok=false 且带 issues 时，"
            "说明工单有缺陷，你要向工程师追问这些缺口，补齐后重新调用。"
        )

    if scenarios:
        description += " 任务场景：" + "；".join(
            f"{ref}（{flow.name}，输入：{', '.join(flow.input_keys)}）"
            for ref, flow in scenarios.items()
        )

    return StructuredTool.from_function(
        func=run,
        name="publish_work_order",
        description=description,
        args_schema={
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "要达成的目标"},
                "acceptance": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "可判定的验收条件",
                },
                "inputs": {
                    "type": "object",
                    "description": "输入文件，键为用途，值为工作区相对路径",
                    "additionalProperties": {"type": "string"},
                },
                "constraints": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "必须遵守的硬性约束",
                },
                "scenario": {"type": "string", "description": "已识别的任务场景引用"},
                "expected_version": {
                    "type": "integer",
                    "description": "期望的当前版本；0 表示新建",
                },
            },
            "required": ["goal", "acceptance"],
            "additionalProperties": False,
        },
    )


def build_tools_for_agent(
    registry: Any,
    agent: Any,
    workflow: WorkflowSpec | None,
    tracker: StepTracker | None,
    workspace: Path,
    extra_dirs: tuple[Path, ...] = (),
    on_event: Callable[[str, dict[str, Any]], None] | None = None,
    allow_run_python: bool = False,
    python_timeout: int = 30,
) -> tuple[list[StructuredTool], list[str], list[str]]:
    """Build every tool the agent may ever use; return (tools, general_names, visible_now)."""
    tools: list[StructuredTool] = []
    general: list[str] = []
    step_tools: dict[str, StructuredTool] = {}

    if workflow is not None and tracker is not None:
        for step in workflow.steps:
            spec = registry.tool(f"{workflow.plugin}:{step.tool}")
            step_tools[step.id] = build_step_tool(
                spec, step, tracker, workspace, extra_dirs, on_event
            )
        tools.extend(step_tools.values())

    for ref in agent.tools:
        name = ref.partition(":")[2]
        if name == "run_python":
            tools.append(build_run_python_tool(workspace, timeout=python_timeout))
            general.append("run_python")
            continue
        spec = registry.tool(ref)
        if spec.id in step_tools:
            continue
        tools.append(build_general_tool(spec, workspace, extra_dirs, on_event))
        general.append(spec.id)
    return tools, general, visible_tools(workflow, tracker, general)
