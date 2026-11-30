"""Entry point: encoding setup, argument parsing, single-shot or REPL mode."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
from pathlib import Path  # noqa: E402

from .agents.pair import tokens_of  # noqa: E402
from .app import HarnessApp, build_app  # noqa: E402
from .config import ConfigError  # noqa: E402
from .contracts import ContractError  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness",
        description="AutoSAR CP Agent Harness",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--profile", default="autosar", help="profile id (default: autosar)")
    parser.add_argument("--order", default="WO-001", help="work order id")
    parser.add_argument("--root", default=None, help="resource root holding config.yaml")
    parser.add_argument("--run-id", default=None, help="workspace directory name")
    parser.add_argument("--workspace", default=None, help="explicit workspace path")
    parser.add_argument("--mode", choices=["repl", "chat", "dev", "status"], default="repl")
    parser.add_argument("--message", default=None, help="single message for --mode chat")
    parser.add_argument("--workflow", default=None, help="override the profile workflow")
    parser.add_argument(
        "--no-autostart",
        action="store_true",
        help="publish only; do not hand the work order to the dev agent",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--list", action="store_true", help="list registry contents and exit")
    return parser


def _print_registry(app: HarnessApp) -> None:
    registry = app.registry
    for plugin_id, manifest in sorted(registry.plugins.items()):
        print(f"[{plugin_id} {manifest.version}]")
        for tool_id, spec in sorted(registry.tools[plugin_id].items()):
            print(f"  tool     {plugin_id}:{tool_id}  exe={spec.exe}")
        for workflow_id, workflow in sorted(registry.workflows[plugin_id].items()):
            print(f"  workflow {plugin_id}:{workflow_id}  {len(workflow.step_ids)} 步")
        for skill_id in sorted(registry.skills[plugin_id]):
            print(f"  skill    {plugin_id}:{skill_id}")
        for prompt_id in sorted(registry.prompts[plugin_id]):
            print(f"  prompt   {plugin_id}:{prompt_id}")
    for profile_id, profile in sorted(registry.profiles.items()):
        print(f"profile {profile_id}: agents={sorted(profile.agents)}")
    for warning in registry.warnings:
        print(f"  ! {warning}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        app = build_app(
            profile_id=args.profile,
            work_order_id=args.order,
            root=Path(args.root) if args.root else None,
            run_id=args.run_id,
            workspace=Path(args.workspace).resolve() if args.workspace else None,
            autostart=not args.no_autostart,
        )
    except (ConfigError, ContractError) as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    if args.list:
        _print_registry(app)
        return 0

    if app.registry.warnings:
        for warning in app.registry.warnings:
            app.renderer.emit({"type": "note", "message": warning})

    try:
        if args.mode == "repl":
            app.repl()
            return 0
        if args.mode == "status":
            app.print_work_order()
            app.print_steps()
            return 0
        if args.mode == "chat":
            if not args.message:
                print("--message 必填", file=sys.stderr)
                return 2
            final = app.chat(args.message)
            if args.json:
                print(json.dumps({"tokens": tokens_of(final), "messages": len(final.get("messages", []))}))
            return 0
        if args.mode == "dev":
            if not app.store.head_version(app.work_order_id):
                print("工单不存在，先用 --mode chat 发布工单", file=sys.stderr)
                return 3
            try:
                app.run_dev()
            except ValueError as exc:  # pragma: no cover - profile without workflow
                print(str(exc), file=sys.stderr)
                return 2
            steps = app.workflow_step_ids()
            done = app.done_steps()
            if args.json:
                print(json.dumps({"done": len(done), "total": len(steps), "steps": done}))
            return 0 if len(done) == len(steps) else 4
    except KeyboardInterrupt:
        print("\n已中断", file=sys.stderr)
        return 130
    except Exception as exc:  # noqa: BLE001 - surface, do not crash the shell
        print(f"运行失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
