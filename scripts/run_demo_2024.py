"""End-to-end demo against the real docker MongoDB.

Workflow:
  1. ingest all v2-verified events with pub_date in 2024-01-01 .. 2024-12-31
  2. for each focus industry, tick monthly so forget_gate advances on the right calendar
  3. print final PolicyState + memory cells + trade evaluation for BUY at end-of-year

Requires docker desktop running with the trading_policy MongoDB populated.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pymongo import MongoClient

from policy_gate.adapters.trading_policy_source import TradingPolicySource
from policy_gate.config import CONFIG
from policy_gate.gates import trade_gate
from policy_gate.memory.mongo_store import MongoStore
from policy_gate.pipeline import ingest, tick_industry

FOCUS_INDUSTRIES = ["电力设备", "房地产", "电子", "计算机", "汽车"]
WINDOW_START = datetime(2024, 1, 1, tzinfo=UTC)
WINDOW_END = datetime(2024, 12, 31, tzinfo=UTC)


def _month_end_ticks(start: datetime, end: datetime) -> list[datetime]:
    out = []
    y, m = start.year, start.month
    while datetime(y, m, 28, tzinfo=UTC) <= end:
        # use the 28th as a safe "month tick"
        out.append(datetime(y, m, 28, tzinfo=UTC))
        m += 1
        if m > 12:
            y += 1
            m = 1
    return out


def main() -> None:
    client = MongoClient(CONFIG.mongo_uri, tz_aware=True, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
    except Exception as e:
        raise SystemExit(
            f"Cannot connect to MongoDB at {CONFIG.mongo_uri}. Is docker desktop running? ({e})"
        ) from e

    source = TradingPolicySource(client[CONFIG.source_db])
    store = MongoStore(client[CONFIG.gate_db])

    print(f"--- ingesting {WINDOW_START.date()} .. {WINDOW_END.date()} (v2 only) ---")
    summary = ingest(
        source, store, since=WINDOW_START, until=WINDOW_END, prefer_v2_only=True
    )
    print(json.dumps(summary.model_dump(), indent=2, ensure_ascii=False))

    print("\n--- ticking month-end for focus industries ---")
    for tick_date in _month_end_ticks(WINDOW_START, WINDOW_END):
        for industry in FOCUS_INDUSTRIES:
            tick_industry(industry, tick_date, store)

    final_at = WINDOW_END
    print(f"\n--- final states at {final_at.date()} ---")
    for industry in FOCUS_INDUSTRIES:
        state = tick_industry(industry, final_at, store)
        adj = trade_gate.judge(state, "BUY")
        cells = store.find_cells(industry=industry)
        print(f"\n== {industry} ==")
        print(json.dumps(state.model_dump(), indent=2, ensure_ascii=False, default=str))
        print(f"  active cells: {len(cells)}")
        for c in cells:
            print(
                f"    [{c.period:5s}] {c.theme:8s} {c.direction:8s} "
                f"intensity={c.intensity:.2f} status={c.status}"
            )
        print("  BUY → ", json.dumps(adj.model_dump(), ensure_ascii=False))


if __name__ == "__main__":
    main()
