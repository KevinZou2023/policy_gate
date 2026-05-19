from datetime import UTC, datetime

from policy_gate import conflict, state_machine
from policy_gate.memory.cell_ops import cell_key
from policy_gate.memory.store import InMemoryStore
from policy_gate.schemas import ConflictReport, MemoryCell, PolicyEvent

NOW = datetime(2024, 9, 30, tzinfo=UTC)


def _cell(
    *,
    industry: str = "光伏设备",
    theme: str = "新能源",
    period: str = "long",
    direction: str = "positive",
    intensity: float = 0.6,
    status: str = "active",
    superseded_by: str | None = None,
    supporting_event_ids: list[str] | None = None,
    suffix: str = "",
) -> MemoryCell:
    return MemoryCell(
        cell_id=cell_key(industry, theme, period, direction) + suffix,
        industry=industry,
        theme=theme,
        direction=direction,  # type: ignore[arg-type]
        period=period,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        intensity=intensity,
        supporting_event_ids=supporting_event_ids or ["e1", "e2"],
        representative_evidence=["e"],
        first_seen=datetime(2024, 1, 1, tzinfo=UTC),
        last_updated=datetime(2024, 1, 1, tzinfo=UTC),
        superseded_by=superseded_by,
    )


def _detect(industry: str, store: InMemoryStore) -> ConflictReport:
    return conflict.detect(industry, store)


def _ev(
    event_id: str,
    *,
    direction: str = "negative",
    period: str = "mid",
    theme: str = "新能源",
    industry: str = "光伏设备",
    pub_date: datetime | None = None,
) -> PolicyEvent:
    return PolicyEvent(
        event_id=event_id,
        source_doc_id="POL-" + event_id,
        source="gov_cn",
        pub_date=pub_date or datetime(2024, 9, 1, tzinfo=UTC),
        industry=industry,
        direction=direction,  # type: ignore[arg-type]
        period=period,  # type: ignore[arg-type]
        theme=theme,
        tool_type="产业规划",
        strength=0.6,
        evidence=["e"],
        extract_confidence=0.85,
    )


def test_stable_positive_all_layers_positive():
    store = InMemoryStore()
    for p in ("long", "mid", "short"):
        store.upsert_cell(_cell(period=p, suffix=f"_{p}", theme=f"t_{p}"))
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "stable_positive"
    assert state.long_bias > 0
    assert state.confidence > 0


def test_stable_negative_all_layers_negative():
    store = InMemoryStore()
    for p in ("long", "mid", "short"):
        store.upsert_cell(_cell(period=p, direction="negative", theme=f"t_{p}", suffix=f"_{p}"))
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "stable_negative"
    assert state.long_bias < 0


def test_short_conflict_when_only_short_opposes():
    store = InMemoryStore()
    store.upsert_cell(_cell(period="long", direction="positive", suffix="_l", theme="t_l"))
    store.upsert_cell(_cell(period="mid", direction="positive", suffix="_m", theme="t_m"))
    store.upsert_cell(_cell(period="short", direction="negative", suffix="_s", theme="t_s"))
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "short_conflict"


def test_mid_reversal_watch_when_opposing_events_accumulate_in_window():
    store = InMemoryStore()
    # Existing positive mid cell
    pos = _cell(period="mid", direction="positive", intensity=0.6, suffix="_p")
    store.upsert_cell(pos)
    # 2 mid-negative events in the 180-day window → trips watch threshold (2)
    for i in range(2):
        store.put_event(_ev(f"neg_{i}", direction="negative", period="mid",
                            pub_date=datetime(2024, 9, 1 + i, tzinfo=UTC)))
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "mid_reversal_watch"


def test_mid_reversal_watch_skipped_when_only_short_period_opposing_events():
    store = InMemoryStore()
    # Mid positive cell + short negative cell (creating real layer disagreement)
    pos = _cell(period="mid", direction="positive", intensity=0.6, suffix="_p")
    neg = _cell(period="short", direction="negative", intensity=0.4, suffix="_n", theme="另一主题")
    store.upsert_cell(pos)
    store.upsert_cell(neg)
    # 5 SHORT-period opposing events — doesn't meet "any mid+" rule
    for i in range(5):
        store.put_event(_ev(f"neg_{i}", direction="negative", period="short",
                            pub_date=datetime(2024, 9, 1 + i, tzinfo=UTC)))
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "short_conflict"


def test_reversed_requires_at_least_two_qualifying_supersedes():
    """A single supersede is only mid_reversal_watch; two qualifying supersedes promote to reversed."""
    store = InMemoryStore()
    # Two negative long cells (different themes), each superseding a historical positive cell.
    for theme in ("产业扶持", "市场监管"):
        new_dom = _cell(
            theme=theme,
            period="long",
            direction="negative",
            intensity=0.8,
            suffix=f"_dom_{theme}",
        )
        store.upsert_cell(new_dom)
        store.upsert_cell(
            _cell(
                theme=theme,
                period="mid",
                direction="positive",
                intensity=0.05,
                status="historical",
                superseded_by=new_dom.cell_id,
                suffix=f"_hist_{theme}",
            )
        )
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "reversed"


def test_single_supersede_only_mid_reversal_watch():
    """A single direction flip is not enough on its own to flip the whole industry."""
    store = InMemoryStore()
    new_dom = _cell(period="long", direction="negative", intensity=0.8, suffix="_dom")
    store.upsert_cell(new_dom)
    store.upsert_cell(
        _cell(
            period="mid",
            direction="positive",
            intensity=0.05,
            status="historical",
            superseded_by=new_dom.cell_id,
            suffix="_old",
        )
    )
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state != "reversed"


def test_reversed_takes_precedence_over_reversal_watch():
    store = InMemoryStore()
    # Two qualifying supersedes (different themes) so we cross the threshold.
    weak_pos = _cell(period="mid", direction="positive", intensity=0.2, suffix="_weak")
    store.upsert_cell(weak_pos)
    for theme in ("产业扶持", "市场监管"):
        new_dom = _cell(
            theme=theme,
            period="long",
            direction="negative",
            intensity=0.8,
            suffix=f"_dom_{theme}",
        )
        store.upsert_cell(new_dom)
        store.upsert_cell(
            _cell(
                theme=theme,
                period="mid",
                direction="positive",
                intensity=0.05,
                status="historical",
                superseded_by=new_dom.cell_id,
                suffix=f"_hist_{theme}",
            )
        )
    # Also inject events that would have triggered mid_reversal_watch otherwise
    for i in range(3):
        store.put_event(_ev(f"neg_{i}", direction="negative", period="mid",
                            pub_date=datetime(2024, 9, 1 + i, tzinfo=UTC)))
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "reversed"


def test_empty_industry_defaults_stable_positive_with_zero_confidence():
    store = InMemoryStore()
    state = state_machine.compute_state("光伏设备", store, _detect("光伏设备", store), NOW)
    assert state.state == "stable_positive"
    assert state.confidence == 0.0
    assert state.long_bias == 0.0


def test_weighted_direction_is_normalized():
    store = InMemoryStore()
    store.upsert_cell(_cell(period="long", direction="positive", intensity=0.8, suffix="_a"))
    store.upsert_cell(_cell(period="long", direction="negative", intensity=0.4, theme="x", suffix="_b"))
    state = state_machine.compute_state("光伏设备", store, ConflictReport(industry="光伏设备"), NOW)
    # net = (0.8 - 0.4)/1.2 = 0.333
    assert abs(state.long_bias - (0.8 - 0.4) / 1.2) < 1e-9


def test_mixed_layers_reduce_confidence():
    store = InMemoryStore()
    store.upsert_cell(_cell(period="long", direction="positive", suffix="_a"))
    store.upsert_cell(_cell(period="mid", direction="negative", suffix="_b", theme="t_m"))
    state = state_machine.compute_state("光伏设备", store, ConflictReport(industry="光伏设备"), NOW)
    # consistency = 1/2 = 0.5, so confidence is at most 0.5
    assert state.confidence <= 0.5
