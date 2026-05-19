import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from policy_gate.adapters.jsonl_source import JsonlSource, load_documents
from policy_gate.schemas import PolicyEvent


def _make_event(event_id: str, pub: datetime, industry: str = "光伏设备") -> dict:
    return {
        "event_id": event_id,
        "source_doc_id": "POL-" + event_id,
        "source": "国家发展改革委",
        "pub_date": pub.isoformat(),
        "industry": industry,
        "direction": "positive",
        "period": "long",
        "theme": "新能源",
        "tool_type": "产业规划",
        "strength": 0.8,
        "evidence": ["关键句"],
        "extract_confidence": 0.9,
    }


def test_jsonl_source_reads_events(tmp_path: Path):
    p = tmp_path / "events.jsonl"
    pub = datetime(2024, 6, 1, tzinfo=UTC)
    with p.open("w", encoding="utf-8") as f:
        for i in range(3):
            f.write(json.dumps(_make_event(f"ev{i}", pub), ensure_ascii=False) + "\n")
    src = JsonlSource(p)
    events = list(src.iter_validated_events())
    assert len(events) == 3
    assert all(isinstance(e, PolicyEvent) for e in events)
    assert events[0].industry == "光伏设备"


def test_jsonl_source_filters_by_date(tmp_path: Path):
    p = tmp_path / "events.jsonl"
    with p.open("w", encoding="utf-8") as f:
        f.write(
            json.dumps(_make_event("ev_jan", datetime(2024, 1, 15, tzinfo=UTC)))
            + "\n"
        )
        f.write(
            json.dumps(_make_event("ev_jul", datetime(2024, 7, 15, tzinfo=UTC)))
            + "\n"
        )
    src = JsonlSource(p)
    out = list(
        src.iter_validated_events(since=datetime(2024, 6, 1, tzinfo=UTC))
    )
    assert [e.event_id for e in out] == ["ev_jul"]


def test_jsonl_source_respects_limit(tmp_path: Path):
    p = tmp_path / "events.jsonl"
    with p.open("w", encoding="utf-8") as f:
        for i in range(5):
            f.write(
                json.dumps(
                    _make_event(f"ev{i}", datetime(2024, 6, 1, tzinfo=UTC))
                )
                + "\n"
            )
    out = list(JsonlSource(p).iter_validated_events(limit=2))
    assert len(out) == 2


def test_jsonl_source_skips_blank_lines(tmp_path: Path):
    p = tmp_path / "events.jsonl"
    pub = datetime(2024, 6, 1, tzinfo=UTC)
    with p.open("w", encoding="utf-8") as f:
        f.write("\n")
        f.write(json.dumps(_make_event("ev1", pub)) + "\n")
        f.write("   \n")
    assert len(list(JsonlSource(p).iter_validated_events())) == 1


def test_jsonl_source_missing_file_raises(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        JsonlSource(tmp_path / "nope.jsonl")


def test_load_documents_keyed_by_policy_id(tmp_path: Path):
    p = tmp_path / "docs.jsonl"
    pub = datetime(2024, 6, 1, tzinfo=UTC)
    docs = [
        {
            "policy_id": "POL-1",
            "title": "关于...的通知",
            "publish_date": pub.isoformat(),
            "source_org": "国务院",
            "content_clean": "全文内容…",
        },
        {
            "policy_id": "POL-2",
            "title": "另一份政策",
            "publish_date": pub.isoformat(),
            "source_org": "发改委",
            "content_clean": "另一份全文…",
        },
    ]
    with p.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    loaded = load_documents(p)
    assert set(loaded.keys()) == {"POL-1", "POL-2"}
    assert loaded["POL-1"]["title"] == "关于...的通知"
    assert isinstance(loaded["POL-2"]["publish_date"], datetime)


def test_load_documents_missing_returns_empty(tmp_path: Path):
    assert load_documents(tmp_path / "nope.jsonl") == {}


def test_jsonl_source_e2e_with_pipeline(tmp_path: Path):
    """Sanity: full ingest works against jsonl source + InMemoryStore."""
    from policy_gate.memory.store import InMemoryStore
    from policy_gate.pipeline import ingest

    p = tmp_path / "events.jsonl"
    pub = datetime(2024, 6, 1, tzinfo=UTC)
    with p.open("w", encoding="utf-8") as f:
        for i in range(3):
            f.write(json.dumps(_make_event(f"ev{i}", pub, industry="新能源")) + "\n")

    store = InMemoryStore()
    summary = ingest(JsonlSource(p), store)
    assert summary.total_events == 3
    assert summary.errors == 0
    assert len(store.find_cells(industry="新能源")) == 1  # all reinforce same cell
