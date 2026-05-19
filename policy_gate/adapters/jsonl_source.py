"""File-based PolicyEvent source — reads an export produced by scripts/export_events.py.

Drop-in replacement for TradingPolicySource when the consumer does not have
access to the upstream trading_policy MongoDB. Same `iter_validated_events`
signature; v2-only because the export script only writes v2.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from policy_gate.schemas import PolicyEvent


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class JsonlSource:
    """Read PolicyEvents from a jsonl file written by export_events.py.

    The companion `policy_documents_v2.jsonl` is not required for pipeline
    operation; it travels alongside so consumers can fetch original text
    by source_doc_id when they need to display evidence in context.
    """

    def __init__(self, events_path: str | Path) -> None:
        self._path = Path(events_path)
        if not self._path.exists():
            raise FileNotFoundError(self._path)

    def iter_validated_events(
        self,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        prefer_v2_only: bool = True,  # kept for signature compatibility; jsonl is already v2
    ) -> Iterator[PolicyEvent]:
        yielded = 0
        with self._path.open("r", encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                doc = json.loads(raw)
                # pub_date may be ISO string after json round-trip
                pub = doc.get("pub_date")
                if isinstance(pub, str):
                    doc["pub_date"] = datetime.fromisoformat(pub)
                ev = PolicyEvent.model_validate(doc)
                pub_utc = _to_utc(ev.pub_date)
                if since is not None and pub_utc < since:
                    continue
                if until is not None and pub_utc > until:
                    continue
                yield ev
                yielded += 1
                if limit is not None and yielded >= limit:
                    return


def load_documents(
    documents_path: str | Path,
) -> dict[str, dict]:
    """Load companion document index keyed by policy_id → {title, content_clean, ...}.

    Use when you need the original cleaned policy text (e.g. for surfacing
    evidence-in-context in a UI). Returns empty dict if the file is missing.
    """
    p = Path(documents_path)
    if not p.exists():
        return {}
    out: dict[str, dict] = {}
    with p.open("r", encoding="utf-8") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            doc = json.loads(raw)
            pid = doc.get("policy_id")
            if pid:
                pub = doc.get("publish_date")
                if isinstance(pub, str):
                    doc["publish_date"] = datetime.fromisoformat(pub)
                out[pid] = doc
    return out
