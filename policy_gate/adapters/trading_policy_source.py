"""Adapter: trading_policy MongoDB → PolicyEvent.

Reads from `policy_db` (read-only):
  - policy_extraction : structured LLM output, filtered by review_status="verified"
  - policy_raw        : joined by policy_id to get publish_date + source_org

v2 documents carry `industry_impacts` (list of per-industry impacts); we expand
one extraction into N PolicyEvent — one per industry. v1 documents (single
`related_industry` string, single `policy_direction`) are skipped by default;
set `prefer_v2_only=False` to include them with best-effort mapping.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from pymongo.database import Database

from policy_gate.schemas import Direction, Period, PolicyEvent

COLL_EXTRACTION = "policy_extraction"
COLL_RAW = "policy_raw"

# time_horizon → PolicyEvent.period
_HORIZON_MAP: dict[str, Period | None] = {
    "short": "short",
    "medium": "mid",
    "long": "long",
    "unknown": None,  # filtered out
}

_VALID_DIRECTIONS: set[Direction] = {"positive", "negative", "neutral"}


def _event_id(source_doc_id: str, industry: str, period: str) -> str:
    h = hashlib.sha1(f"{source_doc_id}|{industry}|{period}".encode()).hexdigest()[:20]
    return f"ev_{h}"


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class TradingPolicySource:
    """Read-only adapter over the trading_policy MongoDB."""

    def __init__(self, db: Database) -> None:
        self._ext = db[COLL_EXTRACTION]
        self._raw = db[COLL_RAW]

    def iter_validated_events(
        self,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        prefer_v2_only: bool = True,
    ) -> Iterator[PolicyEvent]:
        query: dict[str, Any] = {"review_status": "verified"}
        if prefer_v2_only:
            query["prompt_version"] = "v2"

        cursor = self._ext.find(query).sort("extract_time", 1)
        if limit is not None:
            cursor = cursor.limit(limit)

        # Cache raw lookups — many extractions share a policy_id (multi-chunk)
        raw_cache: dict[str, dict | None] = {}

        for ext in cursor:
            pid = ext.get("policy_id")
            if not pid:
                continue
            if pid not in raw_cache:
                raw_cache[pid] = self._raw.find_one({"policy_id": pid})
            raw = raw_cache[pid]
            if not raw:
                continue

            pub = raw.get("publish_date")
            if not isinstance(pub, datetime):
                continue
            pub = _to_utc(pub)
            if since is not None and pub < since:
                continue
            if until is not None and pub > until:
                continue

            yield from _expand_events(ext, raw, pub)


def _expand_events(ext: dict, raw: dict, pub: datetime) -> Iterator[PolicyEvent]:
    """Yield one PolicyEvent per industry impact (v2) or per related_industry (v1)."""
    source = raw.get("source_org") or "gov_cn"
    source_doc_id = str(ext.get("policy_id"))
    theme = ext.get("policy_theme") or "其他"
    tool_type = ext.get("policy_tool") or "unknown"
    extract_confidence = float(ext.get("confidence") or 0.0)

    horizon = (ext.get("time_horizon") or "unknown").lower()
    period = _HORIZON_MAP.get(horizon)
    if period is None:
        return  # unknown / invalid period skipped

    base_evidence = []
    if ext.get("evidence_sentence"):
        base_evidence.append(str(ext["evidence_sentence"]).strip())

    impacts = ext.get("industry_impacts") or []

    if impacts and isinstance(impacts, list):
        for impact in impacts:
            yield from _maybe_event_from_impact(
                impact=impact,
                source=source,
                source_doc_id=source_doc_id,
                theme=theme,
                tool_type=tool_type,
                extract_confidence=extract_confidence,
                period=period,
                pub=pub,
                base_evidence=base_evidence,
            )
        return

    # v1 fallback — single direction, related_industry is list-or-string
    related = ext.get("related_industry")
    direction = (ext.get("policy_direction") or "").lower()
    strength_raw = ext.get("policy_strength")
    if not related or direction not in _VALID_DIRECTIONS:
        return
    if not isinstance(strength_raw, (int, float)):
        return
    strength = max(0, min(5, int(strength_raw))) / 5.0
    if strength == 0:
        return  # 0 == 无法判断，skip
    for ind in _industries_from_v1(related):
        yield PolicyEvent(
            event_id=_event_id(source_doc_id, ind, period),
            source_doc_id=source_doc_id,
            source=source,
            pub_date=pub,
            industry=ind,
            direction=direction,  # type: ignore[arg-type]
            period=period,
            theme=theme,
            tool_type=tool_type,
            strength=strength,
            evidence=base_evidence,
            extract_confidence=extract_confidence,
        )


def _maybe_event_from_impact(
    *,
    impact: dict,
    source: str,
    source_doc_id: str,
    theme: str,
    tool_type: str,
    extract_confidence: float,
    period: Period,
    pub: datetime,
    base_evidence: list[str],
) -> Iterator[PolicyEvent]:
    industry = (impact.get("industry") or "").strip()
    direction = (impact.get("direction") or "").lower()
    strength_raw = impact.get("strength")

    if not industry or direction not in _VALID_DIRECTIONS:
        return
    if not isinstance(strength_raw, (int, float)):
        return
    strength = max(0, min(5, int(strength_raw))) / 5.0
    if strength == 0:
        return  # 0 == 无法判断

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


def _industries_from_v1(related) -> list[str]:
    """v1 `related_industry` is normally a list[str] but historically may be a
    comma/、-separated string."""
    if isinstance(related, list):
        return [str(s).strip() for s in related if str(s).strip()]
    if not isinstance(related, str):
        return []
    for sep in [",", "，", "、", "/", ";", "；"]:
        if sep in related:
            return [p.strip() for p in related.split(sep) if p.strip()]
    return [related.strip()] if related.strip() else []
