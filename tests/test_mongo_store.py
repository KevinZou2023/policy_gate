from datetime import UTC, datetime

import mongomock
import pytest

from policy_gate.memory.cell_ops import new_cell_from_event
from policy_gate.memory.mongo_store import (
    COLL_EVENTS,
    COLL_MEMORY,
    COLL_SNAPSHOTS,
    MongoStore,
)
from policy_gate.schemas import PolicyEvent, PolicyState


@pytest.fixture
def store() -> MongoStore:
    db = mongomock.MongoClient(tz_aware=True)["policy_gate_test"]
    return MongoStore(db)


def _ev(event_id: str, **kw) -> PolicyEvent:
    base = dict(
        source_doc_id="POL-" + event_id,
        source="gov_cn",
        pub_date=datetime(2024, 1, 1, tzinfo=UTC),
        industry="光伏设备",
        direction="positive",
        period="long",
        theme="新能源",
        tool_type="产业规划",
        strength=0.5,
        evidence=["e"],
        extract_confidence=0.8,
    )
    base.update(kw)
    return PolicyEvent(event_id=event_id, **base)


def test_indexes_created(store: MongoStore):
    db = store._db
    assert any("event_id" in ix["key"] for ix in db[COLL_EVENTS].list_indexes())
    assert any("cell_id" in ix["key"] for ix in db[COLL_MEMORY].list_indexes())
    assert any("industry" in ix["key"] for ix in db[COLL_SNAPSHOTS].list_indexes())


def test_event_roundtrip(store: MongoStore):
    ev = _ev("e1")
    store.put_event(ev)
    fetched = store.get_event("e1")
    assert fetched == ev


def test_put_event_idempotent(store: MongoStore):
    store.put_event(_ev("e1"))
    store.put_event(_ev("e1", strength=0.9))
    assert store.get_event("e1").strength == 0.9
    db = store._db
    assert db[COLL_EVENTS].count_documents({}) == 1


def test_find_events_filters(store: MongoStore):
    store.put_event(_ev("e1", pub_date=datetime(2024, 3, 1, tzinfo=UTC)))
    store.put_event(_ev("e2", pub_date=datetime(2024, 1, 1, tzinfo=UTC)))
    store.put_event(_ev("e3", industry="半导体"))
    out = store.find_events(industry="光伏设备")
    assert [e.event_id for e in out] == ["e2", "e1"]

    out = store.find_events(
        industry="光伏设备", since=datetime(2024, 2, 1, tzinfo=UTC)
    )
    assert [e.event_id for e in out] == ["e1"]


def test_cell_roundtrip_and_status_filter(store: MongoStore):
    cell = new_cell_from_event(_ev("e1"))
    store.upsert_cell(cell)
    assert store.get_cell(cell.cell_id) == cell

    suppressed = cell.model_copy(update={"status": "suppressed"})
    store.upsert_cell(suppressed)
    assert store.find_cells(industry="光伏设备") == []
    assert store.find_cells(industry="光伏设备", statuses=("suppressed",))[0] == suppressed


def test_snapshots_ordering(store: MongoStore):
    s1 = PolicyState(
        industry="光伏设备",
        state="stable_positive",
        long_bias=0.5,
        mid_bias=0.5,
        short_bias=0.5,
        confidence=0.7,
        snapshot_at=datetime(2024, 9, 30, tzinfo=UTC),
    )
    s_earlier = s1.model_copy(
        update={"snapshot_at": datetime(2024, 8, 30, tzinfo=UTC)}
    )
    store.save_snapshot(s1)
    store.save_snapshot(s_earlier)
    assert store.latest_snapshot("光伏设备") == s1
    history = store.find_snapshots("光伏设备")
    assert [s.snapshot_at for s in history] == [s_earlier.snapshot_at, s1.snapshot_at]
