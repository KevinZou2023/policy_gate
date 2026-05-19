"""End-to-end smoke test using InMemoryStore + synthetic event streams."""

from datetime import UTC, datetime, timedelta

from policy_gate.memory.store import InMemoryStore
from policy_gate.pipeline import (
    evaluate_trade,
    ingest_events,
    tick_industry,
)
from policy_gate.schemas import PolicyEvent


def _ev(
    event_id: str,
    *,
    direction: str = "positive",
    period: str = "long",
    theme: str = "新能源",
    industry: str = "光伏设备",
    strength: float = 0.6,
    pub_date: datetime | None = None,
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
        evidence=["e"],
        extract_confidence=0.85,
    )


def test_e2e_stable_positive():
    store = InMemoryStore()
    events = [
        _ev("a", period="long", pub_date=datetime(2024, 1, 1, tzinfo=UTC)),
        _ev("b", theme="t2", period="mid", pub_date=datetime(2024, 3, 1, tzinfo=UTC)),
        _ev("c", theme="t3", period="short", pub_date=datetime(2024, 5, 1, tzinfo=UTC)),
    ]
    summary = ingest_events(events, store)
    assert summary.total_events == 3
    assert summary.by_action.get("create", 0) == 3

    state = tick_industry("光伏设备", datetime(2024, 5, 5, tzinfo=UTC), store)
    assert state.state == "stable_positive"


def test_e2e_short_conflict_then_reversal_watch_then_reversed():
    """Inject a long positive baseline, then accumulate negative events that escalate."""
    store = InMemoryStore()
    # Step A: long positive baseline
    ingest_events([_ev("base", period="long", strength=0.8,
                       pub_date=datetime(2024, 1, 1, tzinfo=UTC))], store)
    state_a = tick_industry("光伏设备", datetime(2024, 1, 2, tzinfo=UTC), store)
    assert state_a.state == "stable_positive"

    # Step B: a single short negative event → short_conflict
    ingest_events(
        [_ev("short_neg", direction="negative", period="short", strength=0.4,
             pub_date=datetime(2024, 3, 1, tzinfo=UTC))],
        store,
    )
    state_b = tick_industry("光伏设备", datetime(2024, 3, 2, tzinfo=UTC), store)
    assert state_b.state == "short_conflict"

    # Step C: accumulate 3 mid negative events of growing intensity → mid_reversal_watch
    for i in range(3):
        ingest_events(
            [_ev(f"mid_neg_{i}", direction="negative", period="mid", strength=0.7,
                 pub_date=datetime(2024, 4, 1 + i, tzinfo=UTC))],
            store,
        )
    state_c = tick_industry("光伏设备", datetime(2024, 4, 10, tzinfo=UTC), store)
    assert state_c.state in ("mid_reversal_watch", "reversed")

    # Step D: a second theme also gets superseded — two qualifying supersedes
    # are required for the industry to be considered reversed
    ingest_events(
        [_ev("long_neg", direction="negative", period="long", strength=0.9,
             pub_date=datetime(2024, 5, 1, tzinfo=UTC))],
        store,
    )
    # Second theme: pre-seed a weak positive long cell, then push 3 strong negs
    ingest_events(
        [_ev("base2", period="long", strength=0.4, theme="t2",
             pub_date=datetime(2024, 1, 1, tzinfo=UTC))],
        store,
    )
    for i in range(3):
        ingest_events(
            [_ev(f"t2_neg_{i}", direction="negative", period="long", strength=0.9, theme="t2",
                 pub_date=datetime(2024, 5, 1 + i, tzinfo=UTC))],
            store,
        )
    state_d = tick_industry("光伏设备", datetime(2024, 5, 10, tzinfo=UTC), store)
    assert state_d.state == "reversed"


def test_e2e_evaluate_trade_passes_state_into_gate():
    store = InMemoryStore()
    ingest_events(
        [_ev("a", period="long", direction="positive", strength=0.9,
             pub_date=datetime(2024, 1, 1, tzinfo=UTC))],
        store,
    )
    adj = evaluate_trade("光伏设备", datetime(2024, 1, 2, tzinfo=UTC), "BUY", store)
    assert adj.adjusted_action == "BUY"
    assert adj.confidence_multiplier > 1.0


def test_e2e_ingest_skips_rejected_events():
    store = InMemoryStore()
    events = [
        _ev("low_conf", strength=0.5).model_copy(update={"extract_confidence": 0.3}),
        _ev("good", strength=0.5),
    ]
    summary = ingest_events(events, store)
    assert summary.by_action.get("reject", 0) == 1
    assert summary.by_action.get("create", 0) == 1
    assert len(store.find_cells(industry="光伏设备")) == 1


def test_e2e_natural_decay_over_long_window():
    """A short-period event ingested early should fade out after months without tick reinforcement."""
    store = InMemoryStore()
    ingest_events(
        [_ev("a", period="short", direction="positive", strength=0.7,
             pub_date=datetime(2024, 1, 1, tzinfo=UTC))],
        store,
    )
    far_later = datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=180)
    state = tick_industry("光伏设备", far_later, store)
    # Cell should be historical-ish; bias near zero
    assert abs(state.short_bias) < 0.1
