"""MongoDB-backed MemoryStore. Writes to a dedicated DB; never to the upstream."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING
from pymongo.collection import Collection
from pymongo.database import Database

from policy_gate.memory.store import ACTIVE_STATUSES
from policy_gate.schemas import MemoryCell, PolicyEvent, PolicyState

COLL_EVENTS = "gate_events"
COLL_MEMORY = "gate_memory"
COLL_SNAPSHOTS = "gate_state_snapshots"


class MongoStore:
    """pymongo-backed MemoryStore. Accepts any pymongo-compatible Database
    (including mongomock) so tests don't need a live mongod."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self._events: Collection = db[COLL_EVENTS]
        self._cells: Collection = db[COLL_MEMORY]
        self._snapshots: Collection = db[COLL_SNAPSHOTS]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._events.create_index([("event_id", ASCENDING)], unique=True)
        self._events.create_index([("industry", ASCENDING), ("pub_date", ASCENDING)])
        self._events.create_index([("theme", ASCENDING), ("period", ASCENDING)])

        self._cells.create_index([("cell_id", ASCENDING)], unique=True)
        self._cells.create_index(
            [("industry", ASCENDING), ("period", ASCENDING), ("status", ASCENDING)]
        )

        self._snapshots.create_index(
            [("industry", ASCENDING), ("snapshot_at", DESCENDING)]
        )

    # --- events ---
    def put_event(self, event: PolicyEvent) -> None:
        doc = event.model_dump(mode="python")
        self._events.replace_one({"event_id": event.event_id}, doc, upsert=True)

    def get_event(self, event_id: str) -> PolicyEvent | None:
        doc = self._events.find_one({"event_id": event_id})
        return _to_event(doc) if doc else None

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
        q: dict[str, Any] = {}
        if industry is not None:
            q["industry"] = industry
        if theme is not None:
            q["theme"] = theme
        if direction is not None:
            q["direction"] = direction
        if period is not None:
            q["period"] = period
        date_q: dict[str, Any] = {}
        if since is not None:
            date_q["$gte"] = since
        if until is not None:
            date_q["$lte"] = until
        if date_q:
            q["pub_date"] = date_q
        docs = self._events.find(q).sort("pub_date", ASCENDING)
        return [_to_event(d) for d in docs]

    # --- cells ---
    def upsert_cell(self, cell: MemoryCell) -> None:
        doc = cell.model_dump(mode="python")
        self._cells.replace_one({"cell_id": cell.cell_id}, doc, upsert=True)

    def get_cell(self, cell_id: str) -> MemoryCell | None:
        doc = self._cells.find_one({"cell_id": cell_id})
        return _to_cell(doc) if doc else None

    def find_cells(
        self,
        *,
        industry: str | None = None,
        theme: str | None = None,
        direction: str | None = None,
        period: str | None = None,
        statuses: tuple[str, ...] = ACTIVE_STATUSES,
    ) -> list[MemoryCell]:
        q: dict[str, Any] = {"status": {"$in": list(statuses)}}
        if industry is not None:
            q["industry"] = industry
        if theme is not None:
            q["theme"] = theme
        if direction is not None:
            q["direction"] = direction
        if period is not None:
            q["period"] = period
        return [_to_cell(d) for d in self._cells.find(q)]

    # --- snapshots ---
    def save_snapshot(self, state: PolicyState) -> None:
        self._snapshots.insert_one(state.model_dump(mode="python"))

    def latest_snapshot(self, industry: str) -> PolicyState | None:
        doc = self._snapshots.find_one(
            {"industry": industry}, sort=[("snapshot_at", DESCENDING)]
        )
        return _to_state(doc) if doc else None

    def find_snapshots(
        self, industry: str, since: datetime | None = None
    ) -> list[PolicyState]:
        q: dict[str, Any] = {"industry": industry}
        if since is not None:
            q["snapshot_at"] = {"$gte": since}
        docs = self._snapshots.find(q).sort("snapshot_at", ASCENDING)
        return [_to_state(d) for d in docs]


def _strip(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k != "_id"}


def _to_event(doc: dict) -> PolicyEvent:
    return PolicyEvent.model_validate(_strip(doc))


def _to_cell(doc: dict) -> MemoryCell:
    return MemoryCell.model_validate(_strip(doc))


def _to_state(doc: dict) -> PolicyState:
    return PolicyState.model_validate(_strip(doc))
