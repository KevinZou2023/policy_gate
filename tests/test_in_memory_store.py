from datetime import UTC, datetime

from policy_gate.memory.cell_ops import new_cell_from_event
from policy_gate.memory.store import InMemoryStore
from policy_gate.schemas import PolicyEvent, PolicyState


def _ev(event_id: str, industry: str = "光伏设备", **kwargs) -> PolicyEvent:
    base = dict(
        source_doc_id="POL-" + event_id,
        source="gov_cn",
        pub_date=datetime(2024, 1, 1, tzinfo=UTC),
        industry=industry,
        direction="positive",
        period="long",
        theme="新能源",
        tool_type="产业规划",
        strength=0.5,
        evidence=["e"],
        extract_confidence=0.8,
    )
    base.update(kwargs)
    return PolicyEvent(event_id=event_id, **base)


def test_event_put_get():
    store = InMemoryStore()
    ev = _ev("e1")
    store.put_event(ev)
    assert store.get_event("e1") == ev
    assert store.get_event("missing") is None


def test_find_events_filters_and_sorts():
    store = InMemoryStore()
    store.put_event(_ev("e1", pub_date=datetime(2024, 3, 1, tzinfo=UTC)))
    store.put_event(_ev("e2", pub_date=datetime(2024, 1, 1, tzinfo=UTC)))
    store.put_event(_ev("e3", industry="半导体"))

    out = store.find_events(industry="光伏设备")
    assert [e.event_id for e in out] == ["e2", "e1"]

    out = store.find_events(
        industry="光伏设备",
        since=datetime(2024, 2, 1, tzinfo=UTC),
    )
    assert [e.event_id for e in out] == ["e1"]


def test_cell_upsert_and_find():
    store = InMemoryStore()
    cell = new_cell_from_event(_ev("e1"))
    store.upsert_cell(cell)
    assert store.get_cell(cell.cell_id) == cell

    cells = store.find_cells(industry="光伏设备")
    assert len(cells) == 1


def test_cell_find_filters_by_status():
    store = InMemoryStore()
    cell = new_cell_from_event(_ev("e1"))
    store.upsert_cell(cell)
    suppressed = cell.model_copy(update={"status": "suppressed"})
    store.upsert_cell(suppressed)
    assert store.find_cells(industry="光伏设备") == []
    assert store.find_cells(industry="光伏设备", statuses=("suppressed",)) == [suppressed]
    assert (
        len(store.find_cells(industry="光伏设备", statuses=("active", "suppressed")))
        == 1
    )


def test_snapshots_history_order():
    store = InMemoryStore()
    s1 = PolicyState(
        industry="光伏设备",
        state="stable_positive",
        long_bias=0.5,
        mid_bias=0.5,
        short_bias=0.5,
        confidence=0.7,
        snapshot_at=datetime(2024, 9, 30, tzinfo=UTC),
    )
    s2 = s1.model_copy(update={"snapshot_at": datetime(2024, 8, 30, tzinfo=UTC)})
    store.save_snapshot(s1)
    store.save_snapshot(s2)
    assert store.latest_snapshot("光伏设备") == s1
    history = store.find_snapshots("光伏设备")
    assert [s.snapshot_at for s in history] == [s2.snapshot_at, s1.snapshot_at]
