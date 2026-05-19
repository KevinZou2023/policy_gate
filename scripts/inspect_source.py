"""Connect to docker MongoDB and inspect the upstream trading_policy collections."""

from __future__ import annotations

import json
from datetime import datetime

from pymongo import MongoClient

from policy_gate.config import CONFIG


def _default(o):
    if isinstance(o, datetime):
        return o.isoformat()
    return repr(o)


def main(sample_size: int = 3) -> None:
    client = MongoClient(CONFIG.mongo_uri, tz_aware=True, serverSelectionTimeoutMS=3000)
    try:
        client.admin.command("ping")
    except Exception as e:  # pragma: no cover - explicit error path
        raise SystemExit(
            f"Cannot connect to MongoDB at {CONFIG.mongo_uri}. Start docker desktop / mongod? ({e})"
        ) from e

    db = client[CONFIG.source_db]
    print(f"connected → {CONFIG.mongo_uri} / db={CONFIG.source_db}")

    for coll_name in db.list_collection_names():
        count = db[coll_name].estimated_document_count()
        print(f"\n=== {coll_name} ({count} docs) ===")
        for doc in db[coll_name].find().limit(sample_size):
            doc.pop("_id", None)
            print(json.dumps(doc, ensure_ascii=False, indent=2, default=_default))

    print("\n=== verified extractions by prompt_version ===")
    pipeline = [
        {"$match": {"review_status": "verified"}},
        {"$group": {"_id": "$prompt_version", "n": {"$sum": 1}}},
        {"$sort": {"n": -1}},
    ]
    for row in db["policy_extraction"].aggregate(pipeline):
        print(row)


if __name__ == "__main__":
    main()
