"""End-to-end orchestration: adapter → write_gate → store → forget_gate → state_machine → trade_gate."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import datetime

from policy_gate import conflict, state_machine
from policy_gate.adapters.trading_policy_source import TradingPolicySource
from policy_gate.gates import forget_gate, trade_gate, write_gate
from policy_gate.memory.store import MemoryStore
from policy_gate.schemas import (
    IngestSummary,
    PolicyEvent,
    PolicyState,
    TradeAdjustment,
)


def ingest(
    source: TradingPolicySource,
    store: MemoryStore,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int | None = None,
    prefer_v2_only: bool = True,
) -> IngestSummary:
    """Pull validated events from upstream, run write_gate, persist to store."""
    counts: Counter[str] = Counter()
    total = 0
    errors = 0
    for event in source.iter_validated_events(
        since=since, until=until, limit=limit, prefer_v2_only=prefer_v2_only
    ):
        total += 1
        try:
            if store.get_event(event.event_id) is not None:
                counts["skip_duplicate"] += 1
                continue
            store.put_event(event)
            wr = write_gate.evaluate(event, store)
            counts[wr.action] += 1
            if wr.new_cell is not None and wr.action != "reject":
                store.upsert_cell(wr.new_cell)
        except Exception:
            errors += 1
            counts["error"] += 1
    return IngestSummary(
        total_events=total,
        by_action=dict(counts),
        rejected=counts.get("reject", 0),
        errors=errors,
    )


def ingest_events(
    events: Iterable[PolicyEvent], store: MemoryStore
) -> IngestSummary:
    """Adapter-free variant: feed any iterable of PolicyEvent. Used by demos/tests."""
    counts: Counter[str] = Counter()
    total = 0
    errors = 0
    for ev in events:
        total += 1
        try:
            if store.get_event(ev.event_id) is not None:
                counts["skip_duplicate"] += 1
                continue
            store.put_event(ev)
            wr = write_gate.evaluate(ev, store)
            counts[wr.action] += 1
            if wr.new_cell is not None and wr.action != "reject":
                store.upsert_cell(wr.new_cell)
        except Exception:
            errors += 1
            counts["error"] += 1
    return IngestSummary(
        total_events=total,
        by_action=dict(counts),
        rejected=counts.get("reject", 0),
        errors=errors,
    )


def tick_industry(
    industry: str, now: datetime, store: MemoryStore
) -> PolicyState:
    """Advance forget_gate, redetect conflicts, compute and persist a PolicyState snapshot."""
    forget_gate.tick(industry, now, store)
    report = conflict.detect(industry, store)
    state = state_machine.compute_state(industry, store, report, now)
    store.save_snapshot(state)
    return state


def evaluate_trade(
    industry: str,
    now: datetime,
    original_action: str,
    store: MemoryStore,
) -> TradeAdjustment:
    """End-to-end: tick → state → trade_gate."""
    state = tick_industry(industry, now, store)
    return trade_gate.judge(state, original_action)
