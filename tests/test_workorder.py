"""Work order store: append-only versions, conflicts, persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.agents.workorder import WorkOrderError, WorkOrderStore


@pytest.fixture()
def store(tmp_path: Path) -> WorkOrderStore:
    return WorkOrderStore(tmp_path / "orders.db")


def test_publish_creates_v1(store: WorkOrderStore) -> None:
    order = store.publish(
        work_order_id="WO-1",
        goal="do it",
        acceptance=["a"],
        inputs={"x": "in/x.arxml"},
    )
    assert order.version == 1
    assert order.ref == "WO-1 v1"
    assert order.created_at
    assert store.head_version("WO-1") == 1


def test_versions_only_increase(store: WorkOrderStore) -> None:
    store.publish("WO-1", "g1", ["a"], {})
    second = store.publish("WO-1", "g2", ["b"], {}, expected_version=1)
    assert second.version == 2
    assert store.head_version("WO-1") == 2
    assert store.get("WO-1", 1).goal == "g1"
    assert store.get("WO-1", 2).goal == "g2"
    assert [order.version for order in store.history("WO-1")] == [1, 2]


def test_version_conflict_rejected(store: WorkOrderStore) -> None:
    store.publish("WO-1", "g1", [], {})
    with pytest.raises(WorkOrderError, match="expected v5"):
        store.publish("WO-1", "g2", [], {}, expected_version=5)


def test_publish_on_missing_order_with_expected_version(store: WorkOrderStore) -> None:
    with pytest.raises(WorkOrderError, match="does not exist yet"):
        store.publish("WO-9", "g", [], {}, expected_version=3)


def test_empty_goal_rejected(store: WorkOrderStore) -> None:
    with pytest.raises(WorkOrderError, match="goal must not be empty"):
        store.publish("WO-1", "   ", [], {})


def test_empty_id_rejected(store: WorkOrderStore) -> None:
    with pytest.raises(WorkOrderError, match="work_order_id"):
        store.publish("  ", "g", [], {})


def test_latest_missing_raises(store: WorkOrderStore) -> None:
    with pytest.raises(WorkOrderError, match="not found"):
        store.latest("ghost")


def test_render_contains_sections(store: WorkOrderStore) -> None:
    order = store.publish(
        "WO-1",
        "goal text",
        ["accept 1"],
        {"arxml": "in/a.arxml"},
        constraints=["no float"],
        workflow="autosar:flow_ecuc_baseline",
    )
    text = order.render()
    assert "goal text" in text
    assert "accept 1" in text
    assert "in/a.arxml" in text
    assert "no float" in text
    assert "flow_ecuc_baseline" in text


def test_render_without_optional_fields(store: WorkOrderStore) -> None:
    order = store.publish("WO-1", "g", [], {})
    text = order.render()
    assert "<none>" in text
    assert "<profile default>" in text


def test_store_survives_reopen(tmp_path: Path) -> None:
    path = tmp_path / "orders.db"
    WorkOrderStore(path).publish("WO-1", "g", [], {})
    reopened = WorkOrderStore(path)
    assert reopened.head_version("WO-1") == 1
    assert reopened.latest("WO-1").goal == "g"


def test_list_ids(store: WorkOrderStore) -> None:
    store.publish("WO-2", "g", [], {})
    store.publish("WO-1", "g", [], {})
    assert store.list_ids() == ["WO-1", "WO-2"]


def test_head_version_absent_is_zero(store: WorkOrderStore) -> None:
    assert store.head_version("nope") == 0
