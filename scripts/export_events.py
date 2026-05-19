"""Export v2-verified policy events + their original cleaned documents to JSONL.

Produces two files in the chosen output directory:

  - policy_events_v2.jsonl     one line per PolicyEvent (industry-expanded)
  - policy_documents_v2.jsonl  one line per source policy (joined by source_doc_id)

Together they let downstream consumers (including other instances of
policy_gate via JsonlSource) run without access to the upstream MongoDB.

Usage:
    python -m scripts.export_events --out E:\\policy_gate\\exports
    python -m scripts.export_events --out exports --since 2024-01-01 --until 2025-12-31
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from pymongo import MongoClient

from policy_gate.adapters.trading_policy_source import (
    COLL_RAW,
    TradingPolicySource,
)
from policy_gate.config import CONFIG

COLL_CLEAN = "policy_clean"


def _parse_date(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=UTC)


def _json_default(o):
    if isinstance(o, datetime):
        return o.isoformat()
    raise TypeError(f"unserializable: {type(o)}")


def _iter_documents(
    db, policy_ids: set[str]
) -> Iterator[dict]:
    """One record per unique source policy: id, title, pub_date, source, content."""
    if not policy_ids:
        return
    clean_by_pid = {
        d["policy_id"]: d
        for d in db[COLL_CLEAN].find(
            {"policy_id": {"$in": list(policy_ids)}},
            {"policy_id": 1, "title_clean": 1, "content_clean": 1},
        )
    }
    raw_by_pid = {
        d["policy_id"]: d
        for d in db[COLL_RAW].find(
            {"policy_id": {"$in": list(policy_ids)}},
            {"policy_id": 1, "publish_date": 1, "source_org": 1, "title": 1},
        )
    }
    for pid in sorted(policy_ids):
        clean = clean_by_pid.get(pid, {})
        raw = raw_by_pid.get(pid, {})
        yield {
            "policy_id": pid,
            "title": clean.get("title_clean") or raw.get("title") or "",
            "publish_date": raw.get("publish_date"),
            "source_org": raw.get("source_org") or "",
            "content_clean": clean.get("content_clean") or "",
        }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--since", default=None, help="YYYY-MM-DD (inclusive)")
    ap.add_argument("--until", default=None, help="YYYY-MM-DD (inclusive)")
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    events_path = out_dir / "policy_events_v2.jsonl"
    docs_path = out_dir / "policy_documents_v2.jsonl"

    client = MongoClient(CONFIG.mongo_uri, tz_aware=True, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[CONFIG.source_db]

    source = TradingPolicySource(db)

    policy_ids: set[str] = set()
    event_count = 0
    with events_path.open("w", encoding="utf-8") as fout:
        for ev in source.iter_validated_events(
            since=_parse_date(args.since),
            until=_parse_date(args.until),
            limit=args.limit,
            prefer_v2_only=True,
        ):
            fout.write(json.dumps(ev.model_dump(), ensure_ascii=False, default=_json_default))
            fout.write("\n")
            policy_ids.add(ev.source_doc_id)
            event_count += 1

    doc_count = 0
    with docs_path.open("w", encoding="utf-8") as fout:
        for doc in _iter_documents(db, policy_ids):
            fout.write(json.dumps(doc, ensure_ascii=False, default=_json_default))
            fout.write("\n")
            doc_count += 1

    print(f"events:    {event_count} -> {events_path}  ({events_path.stat().st_size/1024:.1f} KB)")
    print(f"documents: {doc_count} -> {docs_path}  ({docs_path.stat().st_size/1024:.1f} KB)")
    if event_count and not doc_count:
        print("WARNING: events emitted but no documents found — check policy_raw / policy_clean")


if __name__ == "__main__":
    main()
