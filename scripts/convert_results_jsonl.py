"""Convert a bundled `policy_results_*.jsonl` (one row carries source + clean
+ chunk + extraction + validation) into the two-file format JsonlSource expects:

  - policy_events_v2.jsonl     one line per PolicyEvent (industry-expanded)
  - policy_documents_v2.jsonl  one line per source policy (full cleaned text)

Filters to prompt_version="v2" + validation.final_status="verified".

Usage:
    python -m scripts.convert_results_jsonl --in exports/policy_results_2023_2024.jsonl --out exports
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from policy_gate.adapters.trading_policy_source import _HORIZON_MAP, _VALID_DIRECTIONS
from policy_gate.schemas import PolicyEvent


def _event_id(source_doc_id: str, industry: str, period: str) -> str:
    h = hashlib.sha1(f"{source_doc_id}|{industry}|{period}".encode()).hexdigest()[:20]
    return f"ev_{h}"


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _expand_events(row: dict) -> Iterator[PolicyEvent]:
    ext = row.get("extraction") or {}
    val = row.get("validation") or {}
    src = row.get("source") or {}

    if ext.get("prompt_version") != "v2":
        return
    if val.get("final_status") != "verified":
        return

    horizon = (ext.get("time_horizon") or "unknown").lower()
    period = _HORIZON_MAP.get(horizon)
    if period is None:
        return

    pub = _parse_dt(src.get("publish_date"))
    if pub is None:
        return

    source_doc_id = str(ext.get("policy_id") or row.get("policy_id"))
    source = src.get("source_org") or "gov_cn"
    theme = ext.get("policy_theme") or "其他"
    tool_type = ext.get("policy_tool") or "unknown"
    extract_confidence = float(ext.get("confidence") or 0.0)

    base_evidence: list[str] = []
    if ext.get("evidence_sentence"):
        base_evidence.append(str(ext["evidence_sentence"]).strip())

    impacts = ext.get("industry_impacts") or []
    if not (isinstance(impacts, list) and impacts):
        return

    for impact in impacts:
        industry = (impact.get("industry") or "").strip()
        direction = (impact.get("direction") or "").lower()
        s_raw = impact.get("strength")
        if not industry or direction not in _VALID_DIRECTIONS:
            continue
        if not isinstance(s_raw, (int, float)):
            continue
        strength = max(0, min(5, int(s_raw))) / 5.0
        if strength == 0:
            continue
        evidence = list(base_evidence)
        reason = (impact.get("reason") or "").strip()
        if reason and reason not in evidence:
            evidence.append(reason)
        yield PolicyEvent(
            event_id=_event_id(source_doc_id, industry, period),
            source_doc_id=source_doc_id,
            source=source,
            pub_date=pub,
            industry=industry,
            direction=direction,  # type: ignore[arg-type]
            period=period,
            theme=theme,
            tool_type=tool_type,
            strength=strength,
            evidence=evidence,
            extract_confidence=extract_confidence,
        )


def _document_from_row(row: dict) -> dict | None:
    ext = row.get("extraction") or {}
    val = row.get("validation") or {}
    if ext.get("prompt_version") != "v2":
        return None
    if val.get("final_status") != "verified":
        return None
    src = row.get("source") or {}
    chunk = row.get("chunk") or {}
    clean_meta = row.get("clean_meta") or {}
    pid = str(ext.get("policy_id") or row.get("policy_id"))
    if not pid:
        return None
    pub = _parse_dt(src.get("publish_date"))
    title = clean_meta.get("title_clean") or src.get("title") or ""
    content = chunk.get("chunk_text") or ""
    return {
        "policy_id": pid,
        "title": title,
        "publish_date": pub.isoformat() if pub else None,
        "source_org": src.get("source_org") or "",
        "content_clean": content,
    }


def _json_default(o):
    if isinstance(o, datetime):
        return o.isoformat()
    raise TypeError(f"unserializable: {type(o)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", required=True, help="bundled policy_results_*.jsonl")
    ap.add_argument("--out", required=True, help="output directory")
    args = ap.parse_args()

    src_path = Path(args.src)
    if not src_path.exists():
        raise SystemExit(f"input not found: {src_path}")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    events_path = out_dir / "policy_events_v2.jsonl"
    docs_path = out_dir / "policy_documents_v2.jsonl"

    rows = 0
    kept_rows = 0
    event_count = 0
    seen_policies: set[str] = set()
    documents: list[dict] = []

    with src_path.open("r", encoding="utf-8") as fin, events_path.open(
        "w", encoding="utf-8"
    ) as fout:
        for raw in fin:
            raw = raw.strip()
            if not raw:
                continue
            rows += 1
            try:
                row = json.loads(raw)
            except json.JSONDecodeError:
                continue

            row_yielded_any = False
            for ev in _expand_events(row):
                fout.write(json.dumps(ev.model_dump(), ensure_ascii=False, default=_json_default))
                fout.write("\n")
                event_count += 1
                row_yielded_any = True

            if row_yielded_any:
                kept_rows += 1
                doc = _document_from_row(row)
                if doc and doc["policy_id"] not in seen_policies:
                    seen_policies.add(doc["policy_id"])
                    documents.append(doc)

    with docs_path.open("w", encoding="utf-8") as fout:
        for doc in sorted(documents, key=lambda d: d["policy_id"]):
            fout.write(json.dumps(doc, ensure_ascii=False, default=_json_default))
            fout.write("\n")

    print(f"input rows:           {rows}")
    print(f"v2 verified rows:     {kept_rows}")
    print(f"events:    {event_count} -> {events_path}  ({events_path.stat().st_size/1024:.1f} KB)")
    print(f"documents: {len(documents)} -> {docs_path}  ({docs_path.stat().st_size/1024:.1f} KB)")


if __name__ == "__main__":
    main()
