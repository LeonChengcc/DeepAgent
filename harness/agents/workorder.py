"""Work order model with append-only versioning in SQLite."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path


class WorkOrderError(RuntimeError):
    """Raised for version conflicts and missing work orders."""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class WorkOrder:
    id: str
    version: int
    goal: str
    acceptance: list[str] = field(default_factory=list)
    inputs: dict[str, str] = field(default_factory=dict)
    constraints: list[str] = field(default_factory=list)
    created_at: str = ""
    source: str = ""
    workflow: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def ref(self) -> str:
        return f"{self.id} v{self.version}"

    def render(self) -> str:
        """Compact text the dev agent reads instead of chat history."""
        acceptance = [f"- {item}" for item in self.acceptance] or ["- <none>"]
        inputs = [f"- {key}: {value}" for key, value in self.inputs.items()] or ["- <none>"]
        constraints = [f"- {item}" for item in self.constraints] or ["- <none>"]
        lines = [
            f"# Work order {self.id} v{self.version}",
            f"created_at: {self.created_at}",
            f"goal: {self.goal}",
            f"workflow: {self.workflow or '<profile default>'}",
            "",
            "## acceptance",
            *acceptance,
            "",
            "## inputs",
            *inputs,
            "",
            "## constraints",
            *constraints,
        ]
        return "\n".join(lines)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS work_orders (
    id TEXT NOT NULL,
    version INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (id, version)
);
CREATE TABLE IF NOT EXISTS work_order_head (
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL
);
"""


class WorkOrderStore:
    """Append-only store: every change is a new version; heads are tracked separately."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(_SCHEMA)

    # ------------------------------------------------------------ writes

    def publish(
        self,
        work_order_id: str,
        goal: str,
        acceptance: list[str],
        inputs: dict[str, str],
        constraints: list[str] | None = None,
        expected_version: int = 0,
        source: str = "",
        workflow: str = "",
    ) -> WorkOrder:
        """Publish a new version. `expected_version=0` creates the work order."""
        if not goal.strip():
            raise WorkOrderError("goal must not be empty")
        if not work_order_id.strip():
            raise WorkOrderError("work_order_id must not be empty")
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT version FROM work_order_head WHERE id = ?", (work_order_id,)
            ).fetchone()
            head = int(row["version"]) if row else 0
            if head == 0:
                if expected_version not in (0, 1):
                    raise WorkOrderError(f"work order {work_order_id}: does not exist yet")
            elif expected_version and expected_version != head:
                raise WorkOrderError(
                    f"work order {work_order_id}: expected v{expected_version}, head is v{head}"
                )
            version = head + 1
            order = WorkOrder(
                id=work_order_id,
                version=version,
                goal=goal.strip(),
                acceptance=[str(item) for item in acceptance],
                inputs={str(k): str(v) for k, v in inputs.items()},
                constraints=[str(item) for item in (constraints or [])],
                created_at=_now(),
                source=source,
                workflow=workflow,
            )
            conn.execute(
                "INSERT INTO work_orders (id, version, payload, created_at) VALUES (?,?,?,?)",
                (order.id, order.version, json.dumps(order.to_dict(), ensure_ascii=False), order.created_at),
            )
            conn.execute(
                "INSERT INTO work_order_head (id, version) VALUES (?,?) "
                "ON CONFLICT(id) DO UPDATE SET version = excluded.version",
                (order.id, order.version),
            )
        return order

    # ------------------------------------------------------------ reads

    def head_version(self, work_order_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT version FROM work_order_head WHERE id = ?", (work_order_id,)
            ).fetchone()
        return int(row["version"]) if row else 0

    def latest(self, work_order_id: str) -> WorkOrder:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM work_orders WHERE id = ? ORDER BY version DESC LIMIT 1",
                (work_order_id,),
            ).fetchone()
        if row is None:
            raise WorkOrderError(f"work order '{work_order_id}' not found")
        return WorkOrder(**json.loads(row["payload"]))

    def get(self, work_order_id: str, version: int) -> WorkOrder:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM work_orders WHERE id = ? AND version = ?",
                (work_order_id, version),
            ).fetchone()
        if row is None:
            raise WorkOrderError(f"work order '{work_order_id}' v{version} not found")
        return WorkOrder(**json.loads(row["payload"]))

    def history(self, work_order_id: str) -> list[WorkOrder]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM work_orders WHERE id = ? ORDER BY version",
                (work_order_id,),
            ).fetchall()
        return [WorkOrder(**json.loads(row["payload"])) for row in rows]

    def list_ids(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM work_order_head ORDER BY id"
            ).fetchall()
        return [str(row["id"]) for row in rows]
