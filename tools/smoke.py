"""Offline graph integration check. Run with python -m tools.smoke."""
from collections.abc import Callable
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langgraph.store.sqlite import SqliteStore

from harness.__main__ import Harness
from harness.state import Memory


class Scripted(FakeMessagesListChatModel):
    observe: Callable | None = None

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        if self.observe:
            self.observe(self.i, messages)
        return super()._generate(messages, *args, **kwargs)


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"test-{name}-{len(str(args))}"}])


def work(version):
    return dict(expected_version=version, requirement=f"设置周期为 {(version + 1) * 10} ms",
                inputs=["Demo_GetPeriodMs"], acceptance=["周期与需求一致"],
                change_summary="周期调整为 20 ms" if version else "")


def run(project):
    temp_config = project / "harness.yaml"
    h = Harness(temp_config, "s32k-r1", "WO-1")
    result = h.run("intake", "请调整周期", model=Scripted(responses=[
        AIMessage(content="请确认输入和验收标准。"),
    ]))
    assert result["order"] is None, result
    result = h.run("intake", "确认需求、输入和验收标准。", model=Scripted(responses=[
        call("publish_work_order", confirmed=True, **work(0)),
    ]))
    assert result["status"] == "approval_required", result
    result = h.run("intake", decision="approve", model=Scripted(responses=[AIMessage(content="已创建")]))
    assert result["order"]["version"] == 1, result

    source = "/src/Demo.c"
    initial = (h.root / "src/Demo.c").read_text()
    observed = set()

    def observe(index, messages):
        if index == 0:
            assert not any("请调整周期" in message.text for message in messages)
            revision = h.run("intake", "确认将周期修改为 20 ms。", model=Scripted(responses=[
                call("publish_work_order", confirmed=True, **work(1)),
            ]))
            assert revision["status"] == "approval_required", revision
            revision = h.run("intake", decision="approve",
                             model=Scripted(responses=[AIMessage(content="已修订")]))
            assert revision["order"]["version"] == 2, revision
        text = "\n".join(message.text for message in messages)
        for marker in ("工单已更新为 v2", '"version":2', "CP-NO-HEAP",
                       "写入路径受保护", "cross_compile_demo: 1", "工具未授权"):
            if marker in text:
                observed.add(marker)

    result = h.run("dev", model=Scripted(observe=observe, responses=[
        call("write_source", file_path=source, content="stale change"),
        call("write_source", file_path=source, content="void *p = malloc(1);"),
        call("write_source", file_path="/generated/Demo_Cfg.h", content="forbidden"),
        call("write_file", file_path=source, content="native write"),
        call("request_delivery", version=2),
        AIMessage(content="申请独立检查"),
        call("write_source", file_path=source, content=initial.replace("10U", "20U")),
        call("request_delivery", version=2),
        AIMessage(content="已修复并申请检查"),
    ]))
    assert result["status"] == "delivered", result
    evidence = result["evidence"]
    assert evidence["version"] == 2 and all(check["returncode"] == 0 for check in evidence["checks"]), evidence
    assert len(observed) == 6, observed
    assert (h.root / "generated/Demo_Cfg.h").read_bytes() == (
        Path("examples/s32k-r1/generated/Demo_Cfg.h").read_bytes()
    )
    with SqliteStore.from_conn_string(str(h.state / "memory.db")) as store:
        assert len(Memory(store, h.context.baseline, "WO-1", "s").lessons()) == 1
        second = Harness(temp_config, "tc3xx-r2", "WO-2")
        other = Memory(store, second.context.baseline, "WO-2", "other")
        assert other.lessons() == []
        assert store.get(("workorder", "WO-1"), "delivery:v1") is None
    preview = h.run("dev", "请运行诊断。", model=Scripted(responses=[call("preview_check")]))
    assert preview["status"] == "approval_required", preview
    before = set(h.logs.iterdir())
    preview = h.run("dev", decision="approve", model=Scripted(responses=[AIMessage(content="诊断结束")]))
    assert preview["status"] == "development_pending", preview
    assert len(set(h.logs.iterdir()) - before) == 1
    print("PASS: clarify, approve v1, revise during dev to v2, block stale/protected/red-line/native writes,")
    print("      return gate failure, deliver v2, persist evidence, isolate baseline memory.")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        project = Path(folder)
        copy2("harness.yaml", project)
        copytree("config", project / "config")
        copytree("examples", project / "examples")
        (project / "tools").mkdir()
        copy2("tools/demo_check.py", project / "tools")
        run(project)
