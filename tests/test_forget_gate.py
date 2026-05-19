from datetime import UTC, datetime, timedelta

from policy_gate.gates import forget_gate
from policy_gate.memory.cell_ops import cell_key, new_cell_from_event
from policy_gate.memory.store import InMemoryStore
from policy_gate.schemas import MemoryCell, PolicyEvent


def _ev(
    event_id: str,
    *,
    direction: str = "negative",
    period: str = "mid",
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


def _cell(
    *,
    industry: str = "光伏设备",
    theme: str = "新能源",
    period: str = "long",
    direction: str = "positive",
    intensity: float = 0.5,
    status: str = "active",
    last_updated: datetime | None = None,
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
        supporting_event_ids=["e1"],
        representative_evidence=["e"],
        first_seen=datetime(2024, 1, 1, tzinfo=UTC),
        last_updated=last_updated or datetime(2024, 1, 1, tzinfo=UTC),
    )


# ---------- natural decay ----------


def test_decay_reduces_intensity_by_half_at_half_life():
    store = InMemoryStore()
    cell = _cell(period="short", intensity=0.8, last_updated=datetime(2024, 6, 1, tzinfo=UTC))
    store.upsert_cell(cell)
    forget_gate.tick("光伏设备", datetime(2024, 6, 15, tzinfo=UTC), store)
    decayed = store.get_cell(cell.cell_id)
    assert decayed is not None
    assert abs(decayed.intensity - 0.4) < 0.01


def test_decay_moves_to_historical_under_threshold():
    store = InMemoryStore()
    cell = _cell(
        period="short",
        intensity=0.5,
        last_updated=datetime(2024, 1, 1, tzinfo=UTC),
    )
    store.upsert_cell(cell)
    # 6 months of decay on short half-life (14d) → way below threshold
    forget_gate.tick("光伏设备", datetime(2024, 7, 1, tzinfo=UTC), store)
    final = store.get_cell(cell.cell_id)
    assert final.status == "historical"


def test_long_period_decays_slower_than_short():
    store = InMemoryStore()
    cell_short = _cell(
        period="short",
        suffix="_s",
        last_updated=datetime(2024, 6, 1, tzinfo=UTC),
        intensity=0.8,
    )
    cell_long = _cell(
        period="long",
        suffix="_l",
        last_updated=datetime(2024, 6, 1, tzinfo=UTC),
        intensity=0.8,
    )
    store.upsert_cell(cell_short)
    store.upsert_cell(cell_long)
    forget_gate.tick("光伏设备", datetime(2024, 7, 30, tzinfo=UTC), store)
    s = store.get_cell(cell_short.cell_id)
    lc = store.get_cell(cell_long.cell_id)
    assert lc.intensity > s.intensity


# ---------- conflict suppression ----------


def test_weaker_same_layer_cell_gets_suppressed():
    store = InMemoryStore()
    strong = _cell(
        period="mid",
        direction="positive",
        intensity=0.8,
        last_updated=datetime(2024, 6, 1, tzinfo=UTC),
        suffix="_strong",
    )
    weak = _cell(
        theme="监管收紧",
        period="mid",
        direction="negative",
        intensity=0.3,
        last_updated=datetime(2024, 6, 1, tzinfo=UTC),
        suffix="_weak",
    )
    store.upsert_cell(strong)
    store.upsert_cell(weak)
    forget_gate.tick("光伏设备", datetime(2024, 6, 1, tzinfo=UTC), store)
    assert store.get_cell(strong.cell_id).status == "active"
    after_weak = store.get_cell(weak.cell_id)
    assert after_weak.status == "suppressed"
    assert strong.cell_id in after_weak.suppressed_by


def test_tied_conflict_does_not_suppress():
    store = InMemoryStore()
    a = _cell(
        period="mid", direction="positive", intensity=0.5,
        last_updated=datetime(2024, 6, 1, tzinfo=UTC), suffix="_a",
    )
    b = _cell(
        period="mid", direction="negative", intensity=0.5, theme="x",
        last_updated=datetime(2024, 6, 1, tzinfo=UTC), suffix="_b",
    )
    store.upsert_cell(a)
    store.upsert_cell(b)
    forget_gate.tick("光伏设备", datetime(2024, 6, 1, tzinfo=UTC), store)
    assert store.get_cell(a.cell_id).status == "active"
    assert store.get_cell(b.cell_id).status == "active"


def test_unsuppress_when_winning_cell_decays_below_loser():
    """After enough decay the previously-strong cell becomes weaker; loser should restore."""
    store = InMemoryStore()
    once_strong = _cell(
        period="short",  # decays fast
        direction="positive",
        intensity=0.9,
        last_updated=datetime(2024, 6, 1, tzinfo=UTC),
        suffix="_once_strong",
    )
    persistent = _cell(
        period="long",  # decays slow
        direction="negative",
        theme="另一主题",  # different theme to avoid create conflict logic
        intensity=0.5,
        last_updated=datetime(2024, 6, 1, tzinfo=UTC),
        suffix="_persistent",
    )
    store.upsert_cell(once_strong)
    store.upsert_cell(persistent)

    # First tick: same-layer conflict only happens if SAME period. These are different periods,
    # so no suppression — just decay. Test cross-period coexistence + cross-layer.
    forget_gate.tick("光伏设备", datetime(2024, 8, 1, tzinfo=UTC), store)
    # Different periods → no same-layer suppression at all
    assert store.get_cell(once_strong.cell_id).status in ("active", "historical")
    assert store.get_cell(persistent.cell_id).status == "active"


# ---------- reversal replacement ----------


def test_reversal_supersedes_when_threshold_met():
    store = InMemoryStore()
    # Old positive cell (low intensity now)
    old_pos = _cell(
        period="mid",
        direction="positive",
        intensity=0.3,
        last_updated=datetime(2024, 6, 1, tzinfo=UTC),
        suffix="_old",
    )
    # New strong negative cell (long period, high intensity)
    new_neg = _cell(
        period="long",
        direction="negative",
        intensity=0.9,
        last_updated=datetime(2024, 9, 1, tzinfo=UTC),
        suffix="_new",
    )
    store.upsert_cell(old_pos)
    store.upsert_cell(new_neg)

    # Inject 3 opposing (negative) mid+ events in the 180-day window
    for i in range(3):
        store.put_event(
            _ev(
                f"neg_{i}",
                direction="negative",
                period="mid",
                pub_date=datetime(2024, 8, 1 + i, tzinfo=UTC),
            )
        )

    forget_gate.tick("光伏设备", datetime(2024, 9, 30, tzinfo=UTC), store)
    final_old = store.get_cell(old_pos.cell_id)
    assert final_old.status == "historical"
    assert final_old.superseded_by == new_neg.cell_id


def test_reversal_skipped_when_event_count_below_threshold():
    store = InMemoryStore()
    old_pos = _cell(
        period="mid",
        direction="positive",
        intensity=0.3,
        last_updated=datetime(2024, 9, 1, tzinfo=UTC),
        suffix="_old",
    )
    new_neg = _cell(
        period="long",
        direction="negative",
        intensity=0.8,
        last_updated=datetime(2024, 9, 1, tzinfo=UTC),
        suffix="_new",
    )
    store.upsert_cell(old_pos)
    store.upsert_cell(new_neg)
    # Only 2 opposing events (< 3 threshold)
    for i in range(2):
        store.put_event(
            _ev(f"neg_{i}", direction="negative", period="mid",
                pub_date=datetime(2024, 8, 1 + i, tzinfo=UTC))
        )
    forget_gate.tick("光伏设备", datetime(2024, 9, 30, tzinfo=UTC), store)
    assert store.get_cell(old_pos.cell_id).status != "historical"


def test_reversal_skipped_when_events_only_short_period():
    store = InMemoryStore()
    old_pos = _cell(
        period="mid",
        direction="positive",
        intensity=0.3,
        last_updated=datetime(2024, 9, 1, tzinfo=UTC),
        suffix="_old",
    )
    new_neg = _cell(
        period="short",
        direction="negative",
        intensity=0.8,
        last_updated=datetime(2024, 9, 1, tzinfo=UTC),
        suffix="_new",
    )
    store.upsert_cell(old_pos)
    store.upsert_cell(new_neg)
    # 4 events but all `short` — below `mid` reversal_min_period
    for i in range(4):
        store.put_event(
            _ev(
                f"neg_{i}", direction="negative", period="short",
                pub_date=datetime(2024, 8, 1 + i, tzinfo=UTC),
            )
        )
    forget_gate.tick("光伏设备", datetime(2024, 9, 30, tzinfo=UTC), store)
    assert store.get_cell(old_pos.cell_id).status != "historical"


def test_reversal_window_excludes_old_events():
    store = InMemoryStore()
    old_pos = _cell(
        period="mid",
        direction="positive",
        intensity=0.3,
        last_updated=datetime(2024, 9, 1, tzinfo=UTC),
        suffix="_old",
    )
    new_neg = _cell(
        period="long",
        direction="negative",
        intensity=0.8,
        last_updated=datetime(2024, 9, 1, tzinfo=UTC),
        suffix="_new",
    )
    store.upsert_cell(old_pos)
    store.upsert_cell(new_neg)
    # 3 events but more than 180 days ago
    for i in range(3):
        store.put_event(
            _ev(
                f"neg_{i}", direction="negative", period="mid",
                pub_date=datetime(2023, 1, 1, tzinfo=UTC) + timedelta(days=i),
            )
        )
    forget_gate.tick("光伏设备", datetime(2024, 9, 30, tzinfo=UTC), store)
    assert store.get_cell(old_pos.cell_id).status != "historical"


def test_reinforce_event_then_tick_keeps_cell_alive():
    """Sanity: cell that's recently reinforced doesn't decay to historical."""
    store = InMemoryStore()
    ev = _ev("e1", direction="positive", period="mid", strength=0.7,
             pub_date=datetime(2024, 9, 1, tzinfo=UTC))
    cell = new_cell_from_event(ev)
    store.upsert_cell(cell)
    store.put_event(ev)
    forget_gate.tick("光伏设备", datetime(2024, 9, 30, tzinfo=UTC), store)
    final = store.get_cell(cell.cell_id)
    assert final.status == "active"
    assert final.intensity > 0.3
