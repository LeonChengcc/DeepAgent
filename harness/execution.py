from dataclasses import asdict, dataclass
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from langchain_core.tools import tool


@dataclass
class Report:
    tool: str
    returncode: int
    summary: str
    log_path: str


class Exe:
    def __init__(self, name, config, root, logs, project):
        self.name = name
        executable = config["executable"]
        self.program = Path(sys.executable if executable == "$python" else project / executable).resolve()
        if self.program.suffix.lower() != ".exe" or not self.program.is_file():
            raise ValueError(f"无效的 .exe: {self.program}")
        self.args = [str(project / value[9:]) if value.startswith("$project/") else value
                     for value in config["args"]]
        self.cwd = (root / config["cwd"]).resolve(strict=True)
        self.cwd.relative_to(root)
        self.timeout = config["timeout"]
        if self.timeout <= 0:
            raise ValueError(f"{name}: timeout 必须大于零")
        self.logs = logs

    def run(self):
        path = self.logs / f"{self.name}-{uuid4().hex}.log"
        with path.open("wb") as output:
            try:
                result = subprocess.run(
                    [str(self.program), *self.args], cwd=self.cwd, timeout=self.timeout,
                    stdout=output, stderr=subprocess.STDOUT, shell=False, stdin=subprocess.DEVNULL,
                )
                code = result.returncode
            except subprocess.TimeoutExpired:
                output.write(b"\nTimed out\n")
                code = 124
            except OSError as exc:
                output.write(f"\n{exc}\n".encode())
                code = 125
        with path.open("rb") as output:
            head = output.read(4096)
            output.seek(max(0, path.stat().st_size - 4096))
            tail = output.read() if path.stat().st_size > 4096 else b""
        excerpt = (head + (b"\n...\n" + tail if tail else b"")).decode("utf-8", errors="replace")
        lines = excerpt.splitlines()
        errors = [line for line in lines if any(word in line.lower() for word in ("error", "fatal", "failed"))]
        return Report(self.name, code, "\n".join((errors or lines)[-8:])[-1600:], str(path))

    def as_tool(self):
        @tool(self.name)
        def run() -> dict:
            """Run the configured baseline diagnostic and return its result and log path."""
            return asdict(self.run())

        return run


class DeliveryGate:
    def __init__(self, policy, checks):
        if not checks:
            raise ValueError("交付门禁至少需要一项 .exe 检查")
        self.policy = policy
        self.checks = checks

    def verify(self, initial):
        before = self.policy.snapshot()
        issues = self.policy.audit(initial, before)
        reports = []
        if not issues:
            reports = [asdict(check.run()) for check in self.checks]
            after = self.policy.snapshot()
            if before != after:
                issues.append("门禁执行期间工作区发生变化")
            for report in reports:
                if report["returncode"]:
                    issues.append(f'{report["tool"]}: {report["returncode"]} {report["summary"]}')
        return issues, reports, before
