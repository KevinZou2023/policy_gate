from datetime import UTC, datetime

from policy_gate.gates import write_gate
from policy_gate.memory.cell_ops import new_cell_from_event
from policy_gate.memory.store import InMemoryStore
from policy_gate.schemas import PolicyEvent


def _ev(
    event_id: str = "ev1",
    *,
    industry: str = "光伏设备",
    theme: str = "新能源",
    period: str = "long",
    direction: str = "positive",
    strength: float = 0.6,
    extract_confidence: float = 0.85,
    pub_date: datetime | None = None,
    evidence: list[str] | None = None,
) -> PolicyEvent:
    return PolicyEvent(
        event_id=event_id,
        source_doc_id="POL-" + event_id,
        source="gov_cn",
        pub_date=pub_date or datetime(2024, 6, 1, tzinfo=UTC),
        industry=industry,
        direction=direction,  # type: ignore[arg-type]
        period=period,  # type: ignore[arg-type]
        theme=theme,
        tool_type="产业规划",
        strength=strength,
        evidence=evidence if evidence is not None else ["e"],
        extract_confidence=extract_confidence,
    )


def test_reject_low_confidence():
    store = InMemoryStore()
    res = write_gate.evaluate(_ev(extract_confidence=0.3), store)
    assert res.action == "reject"
    assert "confidence" in res.note


def test_reject_neutral_direction():
    store = InMemoryStore()
    res = write_gate.evaluate(_ev(direction="neutral"), store)
    assert res.action == "reject"
    assert "neutral" in res.note


def test_reject_no_evidence():
    store = InMemoryStore()
    res = write_gate.evaluate(_ev(evidence=[]), store)
    assert res.action == "reject"


def test_create_when_no_existing_cell():
    store = InMemoryStore()
    res = write_gate.evaluate(_ev("e1"), store)
    assert res.action == "create"
    assert res.new_cell is not None
    assert res.new_cell.intensity == 0.6
    assert res.new_cell.supporting_event_ids == ["e1"]


def test_reinforce_existing_same_direction_cell():
    store = InMemoryStore()
    ev1 = _ev("e1", strength=0.4)
    res1 = write_gate.evaluate(ev1, store)
    store.upsert_cell(res1.new_cell)

    ev2 = _ev("e2", strength=0.8, pub_date=datetime(2024, 7, 1, tzinfo=UTC))
    res2 = write_gate.evaluate(ev2, store)
    assert res2.action == "reinforce"
    assert res2.new_cell is not None
    assert res2.new_cell.cell_id == res1.new_cell.cell_id
    assert res2.new_cell.intensity > res1.new_cell.intensity
    assert res2.new_cell.supporting_event_ids == ["e1", "e2"]


def test_conflict_when_opposing_exists_but_new_event_weaker():
    store = InMemoryStore()
    strong_pos = _ev("pos", direction="positive", period="long", strength=0.9)
    store.upsert_cell(new_cell_from_event(strong_pos))

    # New short negative event of mild strength — neither stronger nor longer
    new_neg = _ev("neg", direction="negative", period="short", strength=0.4)
    res = write_gate.evaluate(new_neg, store)
    assert res.action == "conflict"
    assert res.new_cell.direction == "negative"
    assert res.new_cell.period == "short"
    # Both cells live now
    store.upsert_cell(res.new_cell)
    assert {c.direction for c in store.find_cells(industry="光伏设备", theme="新能源")} == {
        "positive",
        "negative",
    }


def test_reversal_candidate_when_opposing_weaker_and_new_event_stronger_and_longer():
    store = InMemoryStore()
    weak_pos = _ev("pos", direction="positive", period="short", strength=0.3)
    store.upsert_cell(new_cell_from_event(weak_pos))

    strong_neg = _ev("neg", direction="negative", period="long", strength=0.9)
    res = write_gate.evaluate(strong_neg, store)
    assert res.action == "reversal_candidate"
    assert res.new_cell.direction == "negative"
    assert res.new_cell.period == "long"


def test_reversal_requires_strictly_stronger_than_avg():
    store = InMemoryStore()
    pos_cell = new_cell_from_event(
        _ev("pos", direction="positive", period="long", strength=0.6)
    )
    store.upsert_cell(pos_cell)

    # Same strength, same period → not reversal (must be strictly greater strength)
    same_neg = _ev("neg", direction="negative", period="long", strength=0.6)
    res = write_gate.evaluate(same_neg, store)
    assert res.action == "conflict"


def test_reinforce_only_within_same_period():
    store = InMemoryStore()
    long_pos = _ev("p1", direction="positive", period="long", strength=0.4)
    store.upsert_cell(new_cell_from_event(long_pos))

    # Same direction but DIFFERENT period → should create a new cell (not reinforce)
    short_pos = _ev("p2", direction="positive", period="short", strength=0.5)
    res = write_gate.evaluate(short_pos, store)
    assert res.action == "create"  # different period = different cell key
    assert res.new_cell.period == "short"
    assert res.new_cell.cell_id != new_cell_from_event(long_pos).cell_id


def test_suppressed_opposing_cell_does_not_trigger_conflict():
    """A suppressed opposing cell is dormant — new same-period direction should `create`,
    not `conflict`, because suppressed cells aren't in default active filter."""
    store = InMemoryStore()
    pos_cell = new_cell_from_event(_ev("p1", direction="positive", period="long", strength=0.5))
    suppressed = pos_cell.model_copy(update={"status": "suppressed"})
    store.upsert_cell(suppressed)

    new_neg = _ev("n1", direction="negative", period="short", strength=0.5)
    res = write_gate.evaluate(new_neg, store)
    assert res.action == "create"
