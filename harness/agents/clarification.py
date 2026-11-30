"""A clarification belongs to one version of a development work order."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.tools import StructuredTool


class Clarification:
    def __init__(self, workspace: Path) -> None:
        self.path = workspace / "clarification.json"

    def read(self) -> dict[str, str]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def pending(self) -> bool:
        request = self.read()
        return bool(request and not request.get("answer"))

    def _write(self, request: dict[str, str]) -> None:
        self.path.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")

    def request(self, question: str, evidence: str) -> dict[str, str | bool]:
        """Ask the engineer a question and pause development until Intake records the answer."""
        if self.pending():
            return {"ok": False, "log": "已有待回复的澄清请求"}
        if not question.strip():
            return {"ok": False, "log": "请说明需要工程师确认的问题"}
        self._write({"question": question, "evidence": evidence})
        return {"ok": True, "log": "澄清请求已提交，请结束本轮开发。"}

    def answer(self, answer: str) -> dict[str, str | bool]:
        """Record the engineer's confirmed answer when the existing work order can still be used."""
        if not self.pending():
            return {"ok": False, "log": "当前工单没有待回复的澄清请求"}
        if not answer.strip():
            return {"ok": False, "log": "请记录工程师给出的明确答复"}
        self._write({**self.read(), "answer": answer})
        return {"ok": True, "log": "答复已记录，可继续当前工单。"}

    def request_tool(self) -> StructuredTool:
        return StructuredTool.from_function(self.request, name="request_clarification")

    def answer_tool(self) -> StructuredTool:
        return StructuredTool.from_function(self.answer, name="answer_clarification")
