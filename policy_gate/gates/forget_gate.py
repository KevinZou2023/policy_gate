"""Forget gate — natural decay + conflict suppression + reversal replacement."""

from __future__ import annotations

from datetime import datetime, timedelta

from policy_gate import conflict
from policy_gate.config import CONFIG, period_at_least
from policy_gate.memory.cell_ops import apply_decay
from policy_gate.memory.store import MemoryStore
from policy_gate.schemas import MemoryCell

_PERIOD_RANK = {"short": 0, "mid": 1, "long": 2}


def tick(industry: str, now: datetime, store: MemoryStore) -> None:
    """Advance forget-gate state for `industry` to `now`. Idempotent within a tick."""
    _unsuppress_all(industry, store)
    _decay_and_archive(industry, now, store)
    _apply_conflict_suppression(industry, store)
    _apply_reversal(industry, now, store)


def _unsuppress_all(industry: str, store: MemoryStore) -> None:
    for c in store.find_cells(industry=industry, statuses=("suppressed",)):
        store.upsert_cell(c.model_copy(update={"status": "active", "suppressed_by": []}))


def _decay_and_archive(industry: str, now: datetime, store: MemoryStore) -> None:
    for c in store.find_cells(industry=industry, statuses=("active",)):
        half_life = CONFIG.half_life_days(c.period)
        decayed = apply_decay(c, now, half_life)
        if decayed.intensity < CONFIG.intensity_historical_threshold:
            decayed = decayed.model_copy(update={"status": "historical"})
        store.upsert_cell(decayed)


def _apply_conflict_suppression(industry: str, store: MemoryStore) -> None:
    report = conflict.detect(industry, store)
    for a, b in report.same_layer_conflicts:
        cell_a = store.get_cell(a)
        cell_b = store.get_cell(b)
        if cell_a is None or cell_b is None:
            continue
        if cell_a.status != "active" or cell_b.status != "active":
            continue
        if cell_a.intensity == cell_b.intensity:
            continue  # no clear loser
        loser, winner = (
            (cell_a, cell_b) if cell_a.intensity < cell_b.intensity else (cell_b, cell_a)
        )
        store.upsert_cell(
            loser.model_copy(update={"status": "suppressed", "suppressed_by": [winner.cell_id]})
        )


def _apply_reversal(industry: str, now: datetime, store: MemoryStore) -> None:
    cfg = CONFIG
    window_start = now - timedelta(days=cfg.reversal_window_days)
    candidates = store.find_cells(industry=industry, statuses=("active", "suppressed"))

    for cell in candidates:
        opposing_dir = _opposite(cell.direction)
        if opposing_dir is None:
            continue
        opp_events = store.find_events(
            industry=industry,
            theme=cell.theme,
            direction=opposing_dir,
            since=window_start,
            until=now,
        )
        if len(opp_events) < cfg.reversal_min_events:
            continue
        if not any(period_at_least(ev.period, cfg.reversal_min_period) for ev in opp_events):
            continue
        opposing_cells = store.find_cells(
            industry=industry,
            theme=cell.theme,
            direction=opposing_dir,
            statuses=("active",),
        )
        if not opposing_cells:
            continue
        dominant = _pick_dominant(opposing_cells)
        if dominant.intensity <= cell.intensity:
            # opposing side not actually dominant enough — keep candidate
            continue
        store.upsert_cell(
            cell.model_copy(
                update={"status": "historical", "superseded_by": dominant.cell_id}
            )
        )


def _opposite(direction: str) -> str | None:
    return {"positive": "negative", "negative": "positive"}.get(direction)


def _pick_dominant(cells: list[MemoryCell]) -> MemoryCell:
    return max(cells, key=lambda c: (_PERIOD_RANK[c.period], c.intensity))
