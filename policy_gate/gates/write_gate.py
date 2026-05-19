"""Write gate — decides whether a PolicyEvent enters memory and how."""

from __future__ import annotations

from policy_gate.config import CONFIG, period_at_least
from policy_gate.memory.cell_ops import merge_event_into_cell, new_cell_from_event
from policy_gate.memory.store import MemoryStore
from policy_gate.schemas import PolicyEvent, WriteResult


def _opposite(direction: str) -> str:
    return {"positive": "negative", "negative": "positive"}.get(direction, direction)


def evaluate(event: PolicyEvent, store: MemoryStore) -> WriteResult:
    # --- Step 1: quality filter -------------------------------------------
    if event.extract_confidence < CONFIG.write_gate_confidence_min:
        return WriteResult(
            event_id=event.event_id, action="reject", note="low_extract_confidence"
        )
    if event.direction == "neutral":
        return WriteResult(
            event_id=event.event_id, action="reject", note="neutral_direction"
        )
    if not event.evidence:
        return WriteResult(event_id=event.event_id, action="reject", note="no_evidence")

    # --- Step 2: period already filled by adapter; no remapping here ------

    # --- Step 3: relation judgment ----------------------------------------
    same_dir = store.find_cells(
        industry=event.industry,
        theme=event.theme,
        period=event.period,
        direction=event.direction,
    )
    if same_dir:
        cell = same_dir[0]
        merged = merge_event_into_cell(
            cell, event, gain=CONFIG.intensity_reinforce_gain
        )
        return WriteResult(
            event_id=event.event_id,
            action="reinforce",
            target_cell_id=cell.cell_id,
            new_cell=merged,
        )

    opposing = store.find_cells(
        industry=event.industry,
        theme=event.theme,
        direction=_opposite(event.direction),
    )

    new_cell = new_cell_from_event(event)

    if not opposing:
        return WriteResult(
            event_id=event.event_id,
            action="create",
            target_cell_id=new_cell.cell_id,
            new_cell=new_cell,
        )

    # Reversal candidate: new event's period >= the longest opposing period
    # AND new event's strength > avg of opposing intensities.
    max_opp_period = max(opposing, key=lambda c: _period_rank(c.period)).period
    avg_opp_strength = sum(c.intensity for c in opposing) / len(opposing)

    if period_at_least(event.period, max_opp_period) and event.strength > avg_opp_strength:
        return WriteResult(
            event_id=event.event_id,
            action="reversal_candidate",
            target_cell_id=new_cell.cell_id,
            new_cell=new_cell,
            note=f"opposing={[c.cell_id for c in opposing]}",
        )

    return WriteResult(
        event_id=event.event_id,
        action="conflict",
        target_cell_id=new_cell.cell_id,
        new_cell=new_cell,
        note=f"opposing={[c.cell_id for c in opposing]}",
    )


_PERIOD_RANK = {"short": 0, "mid": 1, "long": 2}


def _period_rank(p: str) -> int:
    return _PERIOD_RANK[p]
