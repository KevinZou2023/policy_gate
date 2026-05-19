from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from policy_gate.schemas import (
    ConflictReport,
    IngestSummary,
    MemoryCell,
    PolicyEvent,
    PolicyState,
    TradeAdjustment,
    WriteResult,
)


def _now() -> datetime:
    return datetime(2024, 9, 30, tzinfo=UTC)


def test_policy_event_roundtrip():
    ev = PolicyEvent(
        event_id="abc",
        source_doc_id="POL-001",
        source="gov_cn",
        pub_date=_now(),
        industry="光伏设备",
        direction="positive",
        period="long",
        theme="新能源",
        tool_type="产业规划",
        strength=0.8,
        evidence=["原文证据句"],
        extract_confidence=0.9,
    )
    assert ev.model_dump()["industry"] == "光伏设备"
    assert PolicyEvent.model_validate(ev.model_dump()) == ev


def test_policy_event_filters_empty_evidence():
    ev = PolicyEvent(
        event_id="x",
        source_doc_id="y",
        source="gov_cn",
        pub_date=_now(),
        industry="光伏设备",
        direction="positive",
        period="short",
        theme="新能源",
        tool_type="产业规划",
        strength=0.4,
        evidence=["valid", "", "  ", "another"],
        extract_confidence=0.7,
    )
    assert ev.evidence == ["valid", "another"]


def test_policy_event_strength_bounds():
    with pytest.raises(ValidationError):
        PolicyEvent(
            event_id="x",
            source_doc_id="y",
            source="gov_cn",
            pub_date=_now(),
            industry="光伏设备",
            direction="positive",
            period="short",
            theme="新能源",
            tool_type="产业规划",
            strength=1.5,
            evidence=["e"],
            extract_confidence=0.7,
        )


def test_memory_cell_defaults():
    cell = MemoryCell(
        cell_id="c1",
        industry="光伏设备",
        theme="新能源",
        direction="positive",
        period="long",
        intensity=0.5,
        first_seen=_now(),
        last_updated=_now(),
    )
    assert cell.status == "active"
    assert cell.supporting_event_ids == []
    assert cell.suppressed_by == []
    assert cell.superseded_by is None


def test_conflict_report_has_any():
    empty = ConflictReport(industry="光伏设备")
    assert not empty.has_any
    full = ConflictReport(industry="光伏设备", same_layer_conflicts=[("a", "b")])
    assert full.has_any


def test_policy_state_bias_bounds():
    state = PolicyState(
        industry="光伏设备",
        state="stable_positive",
        long_bias=0.8,
        mid_bias=0.6,
        short_bias=0.4,
        confidence=0.7,
        snapshot_at=_now(),
    )
    assert state.rationale == ""

    with pytest.raises(ValidationError):
        PolicyState(
            industry="x",
            state="stable_positive",
            long_bias=2.0,
            mid_bias=0,
            short_bias=0,
            confidence=0.5,
            snapshot_at=_now(),
        )


def test_trade_adjustment_basic():
    adj = TradeAdjustment(
        industry="光伏设备",
        original_action="BUY",
        adjusted_action="HOLD",
        confidence_multiplier=0.5,
        veto=False,
        reason="short_conflict",
    )
    assert adj.confidence_multiplier == 0.5


def test_write_result_optional_fields():
    wr = WriteResult(event_id="e1", action="reject", note="confidence too low")
    assert wr.target_cell_id is None
    assert wr.new_cell is None


def test_ingest_summary_defaults():
    s = IngestSummary()
    assert s.total_events == 0
    assert s.by_action == {}
