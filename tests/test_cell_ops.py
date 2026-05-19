from datetime import UTC, datetime, timedelta

from policy_gate.memory.cell_ops import (
    apply_decay,
    cell_key,
    decay_intensity,
    merge_event_into_cell,
    new_cell_from_event,
    reinforce_intensity,
)
from policy_gate.schemas import PolicyEvent


def _ev(
    *,
    event_id: str = "ev1",
    pub_date: datetime | None = None,
    industry: str = "光伏设备",
    theme: str = "新能源",
    period: str = "long",
    direction: str = "positive",
    strength: float = 0.6,
    evidence: list[str] | None = None,
) -> PolicyEvent:
    return PolicyEvent(
        event_id=event_id,
        source_doc_id="POL-" + event_id,
        source="gov_cn",
        pub_date=pub_date or datetime(2024, 1, 1, tzinfo=UTC),
        industry=industry,
        direction=direction,  # type: ignore[arg-type]
        period=period,  # type: ignore[arg-type]
        theme=theme,
        tool_type="产业规划",
        strength=strength,
        evidence=evidence or [f"evidence for {event_id}"],
        extract_confidence=0.85,
    )


def test_cell_key_is_stable():
    a = cell_key("光伏设备", "新能源", "long", "positive")
    b = cell_key("光伏设备", "新能源", "long", "positive")
    c = cell_key("光伏设备", "新能源", "mid", "positive")
    assert a == b
    assert a != c
    assert a.startswith("cell_")


def test_new_cell_from_event():
    ev = _ev(strength=0.7)
    cell = new_cell_from_event(ev)
    assert cell.intensity == 0.7
    assert cell.supporting_event_ids == [ev.event_id]
    assert cell.representative_evidence == ev.evidence
    assert cell.status == "active"
    assert cell.first_seen == ev.pub_date == cell.last_updated


def test_reinforce_intensity_bounded():
    assert reinforce_intensity(0.5, 1.0, 0.3) == 0.5 + 0.5 * 1.0 * 0.3
    assert reinforce_intensity(1.0, 1.0, 0.3) == 1.0
    assert reinforce_intensity(0.0, 0.0, 0.3) == 0.0


def test_merge_event_into_cell_accumulates():
    ev1 = _ev(event_id="e1", strength=0.5, evidence=["a"])
    cell = new_cell_from_event(ev1)

    ev2 = _ev(
        event_id="e2",
        strength=0.8,
        evidence=["b", "a"],  # `a` is dedup
        pub_date=datetime(2024, 2, 1, tzinfo=UTC),
    )
    merged = merge_event_into_cell(cell, ev2, gain=0.3)

    assert merged.cell_id == cell.cell_id
    assert merged.intensity > cell.intensity
    assert merged.supporting_event_ids == ["e1", "e2"]
    assert merged.representative_evidence == ["a", "b"]
    assert merged.last_updated == ev2.pub_date


def test_decay_intensity_halves_at_half_life():
    assert decay_intensity(1.0, 0, 14) == 1.0
    assert abs(decay_intensity(1.0, 14, 14) - 0.5) < 1e-9
    assert abs(decay_intensity(1.0, 28, 14) - 0.25) < 1e-9


def test_apply_decay_updates_last_updated():
    ev = _ev()
    cell = new_cell_from_event(ev)
    later = ev.pub_date + timedelta(days=14)
    decayed = apply_decay(cell, later, half_life_days=14)
    assert abs(decayed.intensity - 0.5 * cell.intensity) < 1e-9
    assert decayed.last_updated == later
