"""MemoryStore abstract interface + InMemoryStore (for tests / dry runs)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from typing import Protocol

from policy_gate.schemas import MemoryCell, PolicyEvent, PolicyState

ACTIVE_STATUSES: tuple[str, ...] = ("active",)


class MemoryStore(Protocol):
    # --- events (archive) ---
    def put_event(self, event: PolicyEvent) -> None: ...
    def get_event(self, event_id: str) -> PolicyEvent | None: ...
    def find_events(
        self,
        *,
        industry: str | None = None,
        theme: str | None = None,
        direction: str | None = None,
        period: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[PolicyEvent]: ...

    # --- cells ---
    def upsert_cell(self, cell: MemoryCell) -> None: ...
    def get_cell(self, cell_id: str) -> MemoryCell | None: ...
    def find_cells(
        self,
        *,
        industry: str | None = None,
        theme: str | None = None,
        direction: str | None = None,
        period: str | None = None,
        statuses: tuple[str, ...] = ACTIVE_STATUSES,
    ) -> list[MemoryCell]: ...

    # --- snapshots ---
    def save_snapshot(self, state: PolicyState) -> None: ...
    def latest_snapshot(self, industry: str) -> PolicyState | None: ...
    def find_snapshots(
        self, industry: str, since: datetime | None = None
    ) -> list[PolicyState]: ...


class InMemoryStore:
    """Reference implementation for tests and dry runs."""

    def __init__(self) -> None:
        self._events: dict[str, PolicyEvent] = {}
        self._cells: dict[str, MemoryCell] = {}
        self._snapshots: dict[str, list[PolicyState]] = defaultdict(list)

    # --- events ---
    def put_event(self, event: PolicyEvent) -> None:
        self._events[event.event_id] = event

    def get_event(self, event_id: str) -> PolicyEvent | None:
        return self._events.get(event_id)

    def find_events(
        self,
        *,
        industry: str | None = None,
        theme: str | None = None,
        direction: str | None = None,
        period: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[PolicyEvent]:
        out: list[PolicyEvent] = []
        for ev in self._events.values():
            if industry is not None and ev.industry != industry:
                continue
            if theme is not None and ev.theme != theme:
                continue
            if direction is not None and ev.direction != direction:
                continue
            if period is not None and ev.period != period:
                continue
            if since is not None and ev.pub_date < since:
                continue
            if until is not None and ev.pub_date > until:
                continue
            out.append(ev)
        out.sort(key=lambda e: e.pub_date)
        return out

    # --- cells ---
    def upsert_cell(self, cell: MemoryCell) -> None:
        self._cells[cell.cell_id] = cell

    def get_cell(self, cell_id: str) -> MemoryCell | None:
        return self._cells.get(cell_id)

    def find_cells(
        self,
        *,
        industry: str | None = None,
        theme: str | None = None,
        direction: str | None = None,
        period: str | None = None,
        statuses: tuple[str, ...] = ACTIVE_STATUSES,
    ) -> list[MemoryCell]:
        out: list[MemoryCell] = []
        for cell in self._cells.values():
            if cell.status not in statuses:
                continue
            if industry is not None and cell.industry != industry:
                continue
            if theme is not None and cell.theme != theme:
                continue
            if direction is not None and cell.direction != direction:
                continue
            if period is not None and cell.period != period:
                continue
            out.append(cell)
        return out

    # --- snapshots ---
    def save_snapshot(self, state: PolicyState) -> None:
        self._snapshots[state.industry].append(state)
        self._snapshots[state.industry].sort(key=lambda s: s.snapshot_at)

    def latest_snapshot(self, industry: str) -> PolicyState | None:
        snaps = self._snapshots.get(industry)
        return snaps[-1] if snaps else None

    def find_snapshots(
        self, industry: str, since: datetime | None = None
    ) -> list[PolicyState]:
        snaps = self._snapshots.get(industry, [])
        if since is None:
            return list(snaps)
        return [s for s in snaps if s.snapshot_at >= since]

    # --- test helpers ---
    def _bulk_load_events(self, events: Iterable[PolicyEvent]) -> None:
        for ev in events:
            self.put_event(ev)
