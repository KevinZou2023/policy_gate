from datetime import UTC, datetime

from policy_gate import conflict
from policy_gate.memory.cell_ops import cell_key
from policy_gate.memory.store import InMemoryStore
from policy_gate.schemas import MemoryCell


def _cell(
    *,
    industry: str = "光伏设备",
    theme: str = "新能源",
    period: str = "long",
    direction: str = "positive",
    intensity: float = 0.5,
    status: str = "active",
) -> MemoryCell:
    return MemoryCell(
        cell_id=cell_key(industry, theme, period, direction) + f"_{status}_{intensity}",
        industry=industry,
        theme=theme,
        direction=direction,  # type: ignore[arg-type]
        period=period,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        intensity=intensity,
        supporting_event_ids=["e1"],
        representative_evidence=["e"],
        first_seen=datetime(2024, 1, 1, tzinfo=UTC),
        last_updated=datetime(2024, 1, 1, tzinfo=UTC),
    )


def test_no_cells_no_conflict():
    store = InMemoryStore()
    report = conflict.detect("光伏设备", store)
    assert not report.has_any


def test_same_layer_conflict_across_themes():
    """Same industry, same period, opposite directions but different themes."""
    store = InMemoryStore()
    store.upsert_cell(
        _cell(theme="融资支持", period="mid", direction="positive", intensity=0.7)
    )
    store.upsert_cell(
        _cell(theme="监管收紧", period="mid", direction="negative", intensity=0.6)
    )
    report = conflict.detect("光伏设备", store)
    assert len(report.same_layer_conflicts) == 1


def test_no_same_layer_when_only_one_direction():
    store = InMemoryStore()
    store.upsert_cell(_cell(direction="positive", intensity=0.6))
    store.upsert_cell(
        _cell(theme="另一主题", direction="positive", intensity=0.4)
    )
    report = conflict.detect("光伏设备", store)
    assert report.same_layer_conflicts == []


def test_cross_layer_conflict():
    """Long net-positive vs mid net-negative."""
    store = InMemoryStore()
    store.upsert_cell(
        _cell(period="long", direction="positive", theme="产业扶持", intensity=0.8)
    )
    store.upsert_cell(
        _cell(period="mid", direction="negative", theme="产能约束", intensity=0.7)
    )
    report = conflict.detect("光伏设备", store)
    assert len(report.cross_layer_conflicts) == 1


def test_no_cross_layer_when_all_layers_agree():
    store = InMemoryStore()
    for period in ("long", "mid", "short"):
        store.upsert_cell(
            _cell(period=period, direction="positive", theme=f"t_{period}", intensity=0.5)
        )
    report = conflict.detect("光伏设备", store)
    assert report.cross_layer_conflicts == []


def test_reversal_candidate_when_opposing_side_dominates():
    """Weak short positive + strong long negative → positive is reversal candidate."""
    store = InMemoryStore()
    pos_cell = _cell(period="short", direction="positive", intensity=0.2)
    neg_cell = _cell(period="long", direction="negative", intensity=0.9)
    store.upsert_cell(pos_cell)
    store.upsert_cell(neg_cell)
    report = conflict.detect("光伏设备", store)
    assert pos_cell.cell_id in report.reversal_candidates
    assert neg_cell.cell_id not in report.reversal_candidates


def test_reversal_candidate_requires_longer_period_AND_more_intensity():
    """Opposing side stronger but same period → not reversal candidate."""
    store = InMemoryStore()
    pos_cell = _cell(period="long", direction="positive", intensity=0.3)
    neg_cell = _cell(period="long", direction="negative", intensity=0.8)
    store.upsert_cell(pos_cell)
    store.upsert_cell(neg_cell)
    report = conflict.detect("光伏设备", store)
    assert report.reversal_candidates == []


def test_suppressed_cells_excluded():
    store = InMemoryStore()
    store.upsert_cell(_cell(direction="positive", intensity=0.5))
    store.upsert_cell(_cell(direction="negative", intensity=0.5, status="suppressed"))
    report = conflict.detect("光伏设备", store)
    assert not report.has_any


def test_industry_isolation():
    store = InMemoryStore()
    store.upsert_cell(_cell(industry="光伏设备", direction="positive", intensity=0.6))
    store.upsert_cell(_cell(industry="半导体", direction="negative", intensity=0.6))
    assert not conflict.detect("光伏设备", store).has_any
    assert not conflict.detect("半导体", store).has_any
