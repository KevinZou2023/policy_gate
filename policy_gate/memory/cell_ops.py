"""Pure functions for building / merging MemoryCells from PolicyEvents."""

from __future__ import annotations

import hashlib
from datetime import datetime

from policy_gate.schemas import MemoryCell, PolicyEvent

MAX_REPRESENTATIVE_EVIDENCE = 5


def cell_key(industry: str, theme: str, period: str, direction: str) -> str:
    raw = f"{industry}|{theme}|{period}|{direction}"
    return "cell_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def new_cell_from_event(event: PolicyEvent) -> MemoryCell:
    return MemoryCell(
        cell_id=cell_key(event.industry, event.theme, event.period, event.direction),
        industry=event.industry,
        theme=event.theme,
        direction=event.direction,
        period=event.period,
        status="active",
        intensity=event.strength,
        supporting_event_ids=[event.event_id],
        representative_evidence=list(event.evidence[:MAX_REPRESENTATIVE_EVIDENCE]),
        first_seen=event.pub_date,
        last_updated=event.pub_date,
    )


def reinforce_intensity(old: float, event_strength: float, gain: float) -> float:
    return min(1.0, old + (1.0 - old) * event_strength * gain)


def merge_event_into_cell(cell: MemoryCell, event: PolicyEvent, gain: float) -> MemoryCell:
    """Return a new MemoryCell that incorporates `event` into `cell` (reinforce)."""
    new_intensity = reinforce_intensity(cell.intensity, event.strength, gain)
    new_evidence = list(cell.representative_evidence)
    for ev in event.evidence:
        if ev not in new_evidence:
            new_evidence.append(ev)
    new_evidence = new_evidence[:MAX_REPRESENTATIVE_EVIDENCE]

    supporting = list(cell.supporting_event_ids)
    if event.event_id not in supporting:
        supporting.append(event.event_id)

    return cell.model_copy(
        update={
            "intensity": new_intensity,
            "supporting_event_ids": supporting,
            "representative_evidence": new_evidence,
            "last_updated": max(cell.last_updated, event.pub_date),
        }
    )


def decay_intensity(old: float, days_since: float, half_life_days: float) -> float:
    if days_since <= 0:
        return old
    return old * (0.5 ** (days_since / half_life_days))


def apply_decay(cell: MemoryCell, now: datetime, half_life_days: float) -> MemoryCell:
    days = (now - cell.last_updated).total_seconds() / 86400.0
    return cell.model_copy(
        update={
            "intensity": decay_intensity(cell.intensity, days, half_life_days),
            "last_updated": now,
        }
    )
