"""Pydantic v2 schemas for policy_gate."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def _coerce_utc(v: datetime) -> datetime:
    """Force any datetime to a tz-aware UTC value (BSON round-trips strip tzinfo)."""
    if v.tzinfo is None:
        return v.replace(tzinfo=UTC)
    return v.astimezone(UTC)

Direction = Literal["positive", "negative", "neutral"]
Period = Literal["long", "mid", "short"]
CellStatus = Literal["active", "suppressed", "historical"]
State = Literal[
    "stable_positive",
    "stable_negative",
    "short_conflict",
    "mid_reversal_watch",
    "reversed",
]
WriteAction = Literal["create", "reinforce", "conflict", "reversal_candidate", "reject"]


class PolicyEvent(BaseModel):
    """A single (policy × industry) event after adapter normalization."""

    event_id: str
    source_doc_id: str
    source: str
    pub_date: datetime
    industry: str
    direction: Direction
    period: Period
    theme: str
    tool_type: str
    strength: float = Field(ge=0.0, le=1.0)
    evidence: list[str]
    extract_confidence: float = Field(ge=0.0, le=1.0)

    @field_validator("evidence")
    @classmethod
    def evidence_nonempty(cls, v: list[str]) -> list[str]:
        return [e for e in v if e and e.strip()]

    @field_validator("pub_date")
    @classmethod
    def _pub_date_utc(cls, v: datetime) -> datetime:
        return _coerce_utc(v)


class MemoryCell(BaseModel):
    """An (industry, theme, period, direction) memory cell aggregating events."""

    cell_id: str
    industry: str
    theme: str
    direction: Direction
    period: Period
    status: CellStatus = "active"
    intensity: float = Field(ge=0.0, le=1.0)
    supporting_event_ids: list[str] = Field(default_factory=list)
    representative_evidence: list[str] = Field(default_factory=list)
    first_seen: datetime
    last_updated: datetime
    suppressed_by: list[str] = Field(default_factory=list)
    superseded_by: str | None = None

    @field_validator("first_seen", "last_updated")
    @classmethod
    def _ts_utc(cls, v: datetime) -> datetime:
        return _coerce_utc(v)


class ConflictReport(BaseModel):
    industry: str
    same_layer_conflicts: list[tuple[str, str]] = Field(default_factory=list)
    cross_layer_conflicts: list[tuple[str, str]] = Field(default_factory=list)
    reversal_candidates: list[str] = Field(default_factory=list)

    @property
    def has_any(self) -> bool:
        return bool(
            self.same_layer_conflicts or self.cross_layer_conflicts or self.reversal_candidates
        )


class PolicyState(BaseModel):
    industry: str
    state: State
    long_bias: float = Field(ge=-1.0, le=1.0)
    mid_bias: float = Field(ge=-1.0, le=1.0)
    short_bias: float = Field(ge=-1.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""
    snapshot_at: datetime

    @field_validator("snapshot_at")
    @classmethod
    def _snapshot_utc(cls, v: datetime) -> datetime:
        return _coerce_utc(v)


class TradeAdjustment(BaseModel):
    industry: str
    original_action: str
    adjusted_action: str
    confidence_multiplier: float = Field(ge=0.0)
    veto: bool = False
    reason: str = ""


class WriteResult(BaseModel):
    """What write_gate produced for a single PolicyEvent."""

    event_id: str
    action: WriteAction
    target_cell_id: str | None = None
    new_cell: MemoryCell | None = None
    note: str = ""


class IngestSummary(BaseModel):
    total_events: int = 0
    by_action: dict[str, int] = Field(default_factory=dict)
    rejected: int = 0
    errors: int = 0
