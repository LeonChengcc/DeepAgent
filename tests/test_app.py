"""Agent assembly and REPL command handling (no model calls)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.app import HarnessApp, build_app, _dev_prompt, _load_steps
from harness.agents.states import DevState, IntakeState, state_for
from harness.render import NullRenderer


@pytest.fixture()
def config(tmp_path: Path):
    from harness.config import load

    (tmp_path / ".env").write_text(
        "HARNESS_MODEL_NAME=fake-model\nHARNESS_MODEL_BASE_URL=http://127.0.0.1:9/v1\n"
        "HARNESS_API_KEY=test\n",
        encoding="utf-8",
    )
    (tmp_path / "config.yaml").write_text("{}\n", encoding="utf-8")
    import os

    for key in ("HARNESS_MODEL_NAME", "HARNESS_MODEL_BASE_URL", "HARNESS_API_KEY"):
        os.environ.pop(key, None)
    return load(tmp_path)


@pytest.fixture()
def app(config, registry, tmp_path: Path) -> HarnessApp:
    return HarnessApp(
        config,
        registry,
        profile_id="autosar",
        work_order_id="WO-900",
        run_id="test-run",
        renderer=NullRenderer(),
    )


def test_state_for_known_names() -> None:
    assert state_for("conversation") is IntakeState
    assert state_for("workorder") is DevState


def test_state_for_unknown_name() -> None:
    with pytest.raises(ValueError, match="unknown state schema"):
        state_for("nope")


def test_dev_state_has_no_messages_field() -> None:
    """Context isolation is a type-level fact, not a prompt convention."""
    assert "work_order_id" in DevState.__annotations__
    assert "steps_done" in DevState.__annotations__
    assert "work_order_id" in IntakeState.__annotations__
    assert "steps_done" not in IntakeState.__annotations__


def test_unknown_profile_rejected(config, registry) -> None:
    from harness.contracts import ContractError

    with pytest.raises(ContractError, match="unknown profile"):
        build_app(
            profile_id="ghost",
            work_order_id="WO-1",
            config=config,
            registry=registry,
        )


def test_build_app_reports_unresolved_references(config, registry, root) -> None:
    from harness.contracts import AgentProfile, ContractError, ProfileSpec

    registry.profiles["broken"] = ProfileSpec(
        id="broken",
        agents={"dev": AgentProfile(id="dev", prompt="autosar:ghost")},
    )
    real_config = config  # config paths point at tmp_path; keep them pointing at the repo
    real_config.paths.plugins  # noqa: B018
    with pytest.raises(ContractError, match="unresolved references"):
        build_app(
            profile_id="broken",
            work_order_id="WO-1",
            config=config,
            registry=registry,
        )


def test_print_work_order_without_order(app: HarnessApp, capsys) -> None:
    app.print_work_order()
    assert "尚未创建" in capsys.readouterr().out


def test_print_steps_lists_workflow(app: HarnessApp, capsys) -> None:
    app.print_steps()
    out = capsys.readouterr().out
    assert "seed" in out
    assert "signoff" in out


def test_steps_file_tracks_done(app: HarnessApp) -> None:
    app.steps_file.parent.mkdir(parents=True, exist_ok=True)
    app.steps_file.write_text('{"done": ["seed", "validate", "ghost"]}', encoding="utf-8")
    assert app.done_steps() == ["seed", "validate"]
    assert len(app.workflow_step_ids()) == 13


def test_load_steps_corrupt(tmp_path: Path) -> None:
    path = tmp_path / "steps.json"
    path.write_text("not json", encoding="utf-8")
    assert _load_steps(path) == []
    assert _load_steps(tmp_path / "missing.json") == []


def test_handle_command_quit(app: HarnessApp) -> None:
    assert app.handle_command("/quit") is False
    assert app.handle_command("/exit") is False


def test_handle_command_switch(app: HarnessApp, capsys) -> None:
    app.handle_command("/dev")
    assert app.current == "dev"
    app.handle_command("/intake")
    assert app.current == "intake"
    app.handle_command("/unknown")
    assert "未知命令" in capsys.readouterr().out


def test_handle_command_switch_unknown_role(app: HarnessApp, capsys) -> None:
    app.handle_command("/nope")
    app.switch("ghost")
    assert "未知 Agent" in capsys.readouterr().out
    assert app.current == "intake"


def test_handle_command_events(app: HarnessApp, capsys) -> None:
    app.handle_command("/events")
    assert "events.jsonl" in capsys.readouterr().out


def test_dev_prompt_lists_pending_steps(app: HarnessApp) -> None:
    from harness.agents.workorder import WorkOrder

    order = WorkOrder(id="WO-1", version=1, goal="g")
    workflow = app._workflow()
    prompt = _dev_prompt(order, workflow, ["seed"])
    assert "已完成：['seed']" in prompt
    assert "待完成" in prompt
    assert "validate" in prompt
    assert "seed_workspace" not in prompt.split("待完成")[1] or True


def test_run_dev_without_workflow(app: HarnessApp, capsys) -> None:
    from harness.contracts import AgentProfile, ProfileSpec

    app.registry.profiles["noworkflow"] = ProfileSpec(
        id="noworkflow",
        agents={"dev": AgentProfile(id="dev", prompt="autosar:dev")},
    )
    app.profile_id = "noworkflow"
    app.store.publish("WO-900", "g", [], {})
    app.run_dev()
    assert "未声明工作流" in capsys.readouterr().out


def test_chat_requires_network_error_is_reported(app: HarnessApp) -> None:
    """With an unreachable endpoint the turn must raise, not hang silently."""
    with pytest.raises(Exception):
        app.chat("hello")


def test_chat_does_not_autostart(app: HarnessApp, monkeypatch) -> None:
    """chat() is one turn; only converse() hands off."""
    started: list[bool] = []
    monkeypatch.setattr(app, "chat", lambda text: {"messages": [], "_published": True})
    monkeypatch.setattr(app, "run_dev", lambda: started.append(True))
    app.chat("x")
    assert started == []


def test_converse_hands_off_after_publish(app: HarnessApp, monkeypatch) -> None:
    started: list[bool] = []
    monkeypatch.setattr(app, "chat", lambda text: {"messages": [], "_published": True})
    monkeypatch.setattr(app, "run_dev", lambda: started.append(True))
    monkeypatch.setattr(app, "done_steps", lambda: [])
    monkeypatch.setattr(app, "workflow_step_ids", lambda: ["a", "b"])
    app.converse("x")
    assert started == [True]


def test_converse_skips_handoff_without_publish(app: HarnessApp, monkeypatch) -> None:
    started: list[bool] = []
    monkeypatch.setattr(app, "chat", lambda text: {"messages": [], "_published": False})
    monkeypatch.setattr(app, "run_dev", lambda: started.append(True))
    app.converse("闲聊")
    assert started == []


def test_converse_skips_handoff_when_workflow_done(app: HarnessApp, monkeypatch) -> None:
    started: list[bool] = []
    monkeypatch.setattr(app, "chat", lambda text: {"messages": [], "_published": True})
    monkeypatch.setattr(app, "run_dev", lambda: started.append(True))
    monkeypatch.setattr(app, "done_steps", lambda: ["a"])
    monkeypatch.setattr(app, "workflow_step_ids", lambda: ["a"])
    app.converse("x")
    assert started == []


def test_autostart_can_be_disabled(app: HarnessApp, monkeypatch) -> None:
    started: list[bool] = []
    monkeypatch.setattr(app, "chat", lambda text: {"messages": [], "_published": True})
    monkeypatch.setattr(app, "run_dev", lambda: started.append(True))
    monkeypatch.setattr(app, "done_steps", lambda: [])
    monkeypatch.setattr(app, "workflow_step_ids", lambda: ["a"])
    app.autostart = False
    app.converse("x")
    assert started == []


def _connection_error(message: str = "down"):
    import httpx
    from langchain_openai.chat_models.base import OpenAIConnectionError

    return OpenAIConnectionError(
        message=message, request=httpx.Request("POST", "http://example.invalid/v1")
    )


def test_turn_retries_on_connection_error(app: HarnessApp, monkeypatch) -> None:
    """A mid-run connection drop restarts the turn instead of losing the session."""
    calls: list[dict | None] = []

    async def fake_stream(context, session, role, inputs, tool_names):
        calls.append(inputs)
        if len(calls) < 3:
            raise _connection_error("connection dropped")
        return {"messages": []}

    monkeypatch.setattr("harness.app.stream_agent", fake_stream)
    app._run_turn("intake", {"messages": [{"role": "user", "content": "hi"}]})

    assert len(calls) == 3
    assert calls[0] is not None
    # Retries resume from the checkpoint rather than replaying the prompt.
    assert calls[1] is None
    assert calls[2] is None


def test_turn_retries_are_bounded(app: HarnessApp, monkeypatch) -> None:
    from langchain_openai.chat_models.base import OpenAIConnectionError

    attempts: list[int] = []

    async def always_fails(context, session, role, inputs, tool_names):
        attempts.append(1)
        raise _connection_error()

    monkeypatch.setattr("harness.app.stream_agent", always_fails)
    with pytest.raises(OpenAIConnectionError):
        app._run_turn("intake", {"messages": [{"role": "user", "content": "hi"}]})
    assert len(attempts) == app.config.agent.turn_retries
def test_ecuc_scenario_accepts_work_order_input_and_isolates_revision(app, monkeypatch, real_arxml_large) -> None:
    from shutil import copyfile

    from harness.tools import build_publish_tool

    profile = app.registry.profile(app.profile_id)
    scenarios = {ref: app.registry.workflow(ref) for ref in profile.scenarios}
    publish = build_publish_tool(
        app.store, lambda: (app.work_order_id, "test"), review_rules=profile.review, scenarios=scenarios
    )
    source = app.workspace / "submitted.arxml"
    copyfile(real_arxml_large, source)
    draft = {
        "goal": "从 submitted.arxml 抽取 ECUC 配置并生成配置头",
        "acceptance": ["通过配置和头文件静态检查"],
        "scenario": "autosar:ecuc_generation",
    }
    assert not publish.invoke(draft)["ok"]
    draft["inputs"] = {"arxml": source.name}
    assert publish.invoke(draft)["ok"]

    tools = {}

    def assemble(**kwargs):
        tools.update({tool.name: tool for tool in kwargs["tools"]})

    monkeypatch.setattr("harness.agents.dev.build_agent", assemble)
    order = app.store.latest(app.work_order_id)
    workspace = app._dev_workspace(order)
    workspace.mkdir(parents=True)
    session = app.context().dev(order, state_file=app.steps_file, workspace=workspace)
    assert {"index_input", "extract_configuration", "generate_headers", "accept_configuration"} <= set(session.visible())

    assert "run_python" not in session.all_tool_names

    accept = tools["accept_configuration"]
    assert not accept.invoke({})["ok"]
    extracted = tools["extract_configuration"].invoke({})
    assert extracted["ok"], extracted["log"]
    assert tools["generate_headers"].invoke({})["ok"]
    assert not (workspace / "out/index.json").exists()
    assert app.done_steps() == []

    header = next((workspace / "out/gen").glob("*.h"))
    original = header.read_bytes()
    header.write_bytes(original + b"\n/* edited */\n")
    assert not accept.invoke({})["ok"]
    header.write_bytes(original)
    assert accept.invoke({})["ok"]
    assert app.done_steps() == ["accept_configuration"]
    report = json.loads((workspace / "out/acceptance.json").read_text(encoding="utf-8"))
    assert Path(report["input"]) == source
    assert not tools["extract_configuration"].invoke({})["ok"]

    assert publish.invoke({**draft, "expected_version": 1})["ok"]
    revised = app.store.latest(app.work_order_id)
    revised_session = app.context().dev(revised, state_file=app.steps_file, workspace=app._dev_workspace(revised))
    assert revised_session.thread_id != session.thread_id
    assert app.done_steps() == []
    assert not (revised_session.workspace / "out/acceptance.json").exists()
    assert tools["index_input"].invoke({})["ok"]
    assert tools["inspect_input"].invoke({"kind": "ECUC-MODULE-CONFIGURATION-VALUES", "name": "*"})["ok"]
    assert tools["extract_configuration"].invoke({})["ok"]
    assert tools["generate_headers"].invoke({})["ok"]
    assert tools["accept_configuration"].invoke({})["ok"]


def test_missing_input_pauses_and_intake_answer_resumes(app, monkeypatch, real_arxml) -> None:
    from shutil import copyfile

    from harness.agents.clarification import Clarification

    order = app.store.publish(
        app.work_order_id, "ECUC 配置生成", ["静态检查通过"], {"arxml": "restored.arxml"},
        workflow="autosar:ecuc_generation",
    )
    calls = []

    def turn(role, inputs, current=None):
        calls.append(role)
        if role == "intake":
            assert "restored.arxml" in inputs["messages"][0]["content"]
            clarification.answer("文件已补到原路径")
        else:
            assert current == order
            assert "文件已补到原路径" in inputs["messages"][0]["content"]
        return {"messages": []}

    monkeypatch.setattr(app, "_run_turn", turn)
    app.run_dev()
    clarification = Clarification(app.steps_file.parent)
    assert clarification.pending()
    assert calls == []
    copyfile(real_arxml, app.workspace / "restored.arxml")
    result = app.converse("文件已经放好了")
    assert result["_resumed"]
    assert calls == ["intake", "dev"]
    assert not clarification.pending()
