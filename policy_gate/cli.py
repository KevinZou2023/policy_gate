"""policy-gate CLI."""

from __future__ import annotations

from datetime import UTC, datetime

import typer
from pymongo import MongoClient

from policy_gate import pipeline
from policy_gate.adapters.trading_policy_source import TradingPolicySource
from policy_gate.config import CONFIG
from policy_gate.memory.mongo_store import MongoStore

app = typer.Typer(add_completion=False, help="Conflict-Aware Hierarchical Policy Memory Gate")


def _parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=UTC)


def _client() -> MongoClient:
    return MongoClient(CONFIG.mongo_uri, tz_aware=True)


def _source(client: MongoClient) -> TradingPolicySource:
    return TradingPolicySource(client[CONFIG.source_db])


def _store(client: MongoClient) -> MongoStore:
    return MongoStore(client[CONFIG.gate_db])


@app.command()
def ingest(
    since: str = typer.Option(..., help="YYYY-MM-DD"),
    until: str = typer.Option(..., help="YYYY-MM-DD"),
    limit: int | None = typer.Option(None, help="Max upstream extractions to consider"),
    prefer_v2_only: bool = typer.Option(True, help="Only v2 prompt_version"),
) -> None:
    client = _client()
    summary = pipeline.ingest(
        _source(client),
        _store(client),
        since=_parse_date(since),
        until=_parse_date(until),
        limit=limit,
        prefer_v2_only=prefer_v2_only,
    )
    typer.echo(summary.model_dump_json(indent=2))


@app.command()
def tick(
    industry: str = typer.Option(...),
    at: str = typer.Option(..., help="YYYY-MM-DD"),
) -> None:
    client = _client()
    state = pipeline.tick_industry(industry, _parse_date(at), _store(client))
    typer.echo(state.model_dump_json(indent=2))


query_app = typer.Typer(add_completion=False, help="Inspect current memory and snapshots")
app.add_typer(query_app, name="query")


@query_app.command("memory")
def query_memory(
    industry: str = typer.Option(...),
    period: str | None = typer.Option(None),
    status: str = typer.Option("active"),
) -> None:
    client = _client()
    store = _store(client)
    cells = store.find_cells(industry=industry, period=period, statuses=(status,))
    for c in cells:
        typer.echo(c.model_dump_json())


@query_app.command("state")
def query_state(
    industry: str = typer.Option(...),
    at: str = typer.Option(..., help="YYYY-MM-DD"),
) -> None:
    """Re-tick the industry at the given date and emit the resulting state."""
    client = _client()
    state = pipeline.tick_industry(industry, _parse_date(at), _store(client))
    typer.echo(state.model_dump_json(indent=2))


@app.command()
def trade(
    industry: str = typer.Option(...),
    at: str = typer.Option(..., help="YYYY-MM-DD"),
    action: str = typer.Option(..., help="BUY / SELL / HOLD / OVERWEIGHT / UNDERWEIGHT"),
) -> None:
    client = _client()
    adj = pipeline.evaluate_trade(industry, _parse_date(at), action, _store(client))
    typer.echo(adj.model_dump_json(indent=2))


@app.command()
def demo() -> None:
    """Run scripts/run_demo_2024.py end-to-end."""
    from scripts import run_demo_2024  # noqa: PLC0415

    run_demo_2024.main()


if __name__ == "__main__":
    app()
