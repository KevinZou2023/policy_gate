from datetime import UTC, datetime

import mongomock
import pytest

from policy_gate.adapters.trading_policy_source import (
    COLL_EXTRACTION,
    COLL_RAW,
    TradingPolicySource,
)


@pytest.fixture
def source_db():
    return mongomock.MongoClient(tz_aware=True)["policy_db_test"]


def _insert_raw(db, policy_id: str, **kw):
    doc = {
        "policy_id": policy_id,
        "publish_date": datetime(2024, 6, 1, tzinfo=UTC),
        "source_org": "国家发展改革委",
        "title": "test",
    }
    doc.update(kw)
    db[COLL_RAW].insert_one(doc)


def _insert_ext(db, **kw):
    doc = {
        "extraction_id": "ext_1",
        "policy_id": "POL-1",
        "model_name": "deepseek-v4-flash",
        "prompt_version": "v2",
        "extract_time": datetime(2024, 6, 2, tzinfo=UTC),
        "policy_theme": "新能源",
        "policy_direction": "positive",
        "policy_strength": 4,
        "time_horizon": "long",
        "policy_tool": "产业规划",
        "evidence_sentence": "支持光伏发电高质量发展。",
        "confidence": 0.9,
        "review_status": "verified",
        "industry_impacts": [
            {"industry": "光伏设备", "direction": "positive", "strength": 4, "reason": "扶持"},
            {"industry": "电池", "direction": "positive", "strength": 3, "reason": "电站需求"},
        ],
    }
    doc.update(kw)
    db[COLL_EXTRACTION].insert_one(doc)


def test_v2_expansion(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(source_db)
    events = list(TradingPolicySource(source_db).iter_validated_events())
    industries = {e.industry for e in events}
    assert industries == {"光伏设备", "电池"}
    e0 = next(e for e in events if e.industry == "光伏设备")
    assert e0.period == "long"
    assert e0.direction == "positive"
    assert e0.strength == pytest.approx(4 / 5)
    assert e0.theme == "新能源"
    assert e0.source_doc_id == "POL-1"
    assert "支持光伏发电高质量发展。" in e0.evidence
    assert "扶持" in e0.evidence


def test_skip_unverified(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(source_db, review_status="pending")
    events = list(TradingPolicySource(source_db).iter_validated_events())
    assert events == []


def test_skip_unknown_time_horizon(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(source_db, time_horizon="unknown")
    assert list(TradingPolicySource(source_db).iter_validated_events()) == []


def test_skip_zero_strength_impact(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(
        source_db,
        industry_impacts=[
            {"industry": "光伏设备", "direction": "positive", "strength": 0, "reason": "无法判断"},
            {"industry": "电池", "direction": "positive", "strength": 3, "reason": "ok"},
        ],
    )
    events = list(TradingPolicySource(source_db).iter_validated_events())
    assert [e.industry for e in events] == ["电池"]


def test_medium_maps_to_mid(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(source_db, time_horizon="medium")
    events = list(TradingPolicySource(source_db).iter_validated_events())
    assert {e.period for e in events} == {"mid"}


def test_date_filter(source_db):
    _insert_raw(source_db, "POL-1", publish_date=datetime(2024, 1, 1, tzinfo=UTC))
    _insert_ext(source_db, extraction_id="ext_a")
    _insert_raw(source_db, "POL-2", publish_date=datetime(2024, 7, 1, tzinfo=UTC))
    _insert_ext(source_db, extraction_id="ext_b", policy_id="POL-2")
    events = list(
        TradingPolicySource(source_db).iter_validated_events(
            since=datetime(2024, 6, 1, tzinfo=UTC)
        )
    )
    assert {e.source_doc_id for e in events} == {"POL-2"}


def test_event_id_stable(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(source_db)
    a = [e.event_id for e in TradingPolicySource(source_db).iter_validated_events()]
    b = [e.event_id for e in TradingPolicySource(source_db).iter_validated_events()]
    assert a == b
    assert len(set(a)) == len(a)


def test_invalid_direction_skipped(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(
        source_db,
        industry_impacts=[
            {"industry": "光伏设备", "direction": "unknown", "strength": 3, "reason": "x"},
            {"industry": "电池", "direction": "negative", "strength": 2, "reason": "y"},
        ],
    )
    events = list(TradingPolicySource(source_db).iter_validated_events())
    assert [e.industry for e in events] == ["电池"]


def test_v1_fallback_when_not_prefer_v2_string_form(source_db):
    _insert_raw(source_db, "POL-1")
    _insert_ext(
        source_db,
        prompt_version="v1",
        industry_impacts=None,
        related_industry="光伏设备、电池",
    )
    # Default prefer_v2_only=True → empty
    assert list(TradingPolicySource(source_db).iter_validated_events()) == []
    # Opting in returns events
    events = list(
        TradingPolicySource(source_db).iter_validated_events(prefer_v2_only=False)
    )
    assert {e.industry for e in events} == {"光伏设备", "电池"}


def test_v1_fallback_related_industry_as_list(source_db):
    """Real upstream v1 stores related_industry as list[str], not string."""
    _insert_raw(source_db, "POL-1")
    _insert_ext(
        source_db,
        prompt_version="v1",
        industry_impacts=None,
        related_industry=["有色金属", "采矿"],
    )
    events = list(
        TradingPolicySource(source_db).iter_validated_events(prefer_v2_only=False)
    )
    assert {e.industry for e in events} == {"有色金属", "采矿"}


def test_skip_missing_raw(source_db):
    # extraction exists but no policy_raw → must skip
    _insert_ext(source_db)
    assert list(TradingPolicySource(source_db).iter_validated_events()) == []
