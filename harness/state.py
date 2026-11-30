from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3

from langgraph.store.base import BaseStore, PutOp
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class WorkOrder(BaseModel):
    work_order_id: str
    baseline: tuple[str, str, str]
    version: int
    requirement: NonEmpty
    inputs: list[NonEmpty] = Field(min_length=1)
    acceptance: list[NonEmpty] = Field(min_length=1)
    change_summary: str
    confirmed: bool = True


class Orders:
    def __init__(self, path: Path):
        self.path = path
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS orders (
                id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL,
                PRIMARY KEY (id, version))""")

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def latest(self, order_id, db=None):
        if db is None:
            with closing(sqlite3.connect(self.path, timeout=15)) as reader:
                return self.latest(order_id, reader)
        row = db.execute(
            "SELECT body FROM orders WHERE id=? ORDER BY version DESC LIMIT 1",
            (order_id,),
        ).fetchone()
        return WorkOrder.model_validate_json(row[0]) if row else None

    def publish(self, order_id, baseline, expected_version, **fields):
        with self.transaction() as db:
            previous = self.latest(order_id, db)
            version = previous.version if previous else 0
            if expected_version != version:
                raise ValueError(f"当前版本为 v{version}，请重新确认后提交")
            if previous and (previous.baseline != baseline or not fields["change_summary"].strip()):
                raise ValueError("基线不可变且修订必须填写变更摘要")
            order = WorkOrder(work_order_id=order_id, baseline=baseline, version=version + 1, **fields)
            db.execute("INSERT INTO orders VALUES (?, ?, ?)", (order_id, order.version, order.model_dump_json()))
            return order


class Memory:
    def __init__(self, store: BaseStore, baseline, order_id, session_id):
        self.store = store
        self.baseline = ("baseline", *baseline)
        self.order = ("workorder", order_id)
        self.session = ("session", session_id)

    def lessons(self):
        return [item.value for item in self.store.search(self.baseline, limit=10)]

    def record_delivery(self, order, digest, reports):
        evidence = {"work_order_id": order.work_order_id, "version": order.version,
                    "snapshot": digest, "checks": reports}
        key = f"{order.work_order_id}:v{order.version}"
        self.store.batch([
            PutOp(self.order, f"delivery:v{order.version}", evidence),
            PutOp(self.session, "delivery", evidence),
            PutOp(self.baseline, key, {"verified": evidence, "acceptance": order.acceptance}),
        ])
        return evidence
