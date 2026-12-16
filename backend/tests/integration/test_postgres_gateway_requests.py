"""GatewayRequestRepository against Postgres: Conduit's records land in the request log."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.conduit.ports import GatewayRequestRecord, GatewayRequestSink
from utinix.vault import api as vault

pytestmark = pytest.mark.integration


def record(**changes: object) -> GatewayRequestRecord:
    values: dict[str, object] = {
        "request_id": uuid.uuid4(),
        "started_at": datetime.now(UTC),
        "route": "general",
        "alias": "reason",
        "model": "served-model",
        "user_hmac": "k3J9xQ2mT8vW1zYb",
        "department": "Billing",
        "reserved_tokens": 2048,
        "prompt_tokens": 900,
        "completion_tokens": 300,
        "latency_ms": 1200,
        "first_token_ms": 180,
        "outcome": "ok",
    }
    values.update(changes)
    return GatewayRequestRecord(**values)  # type: ignore[arg-type] - test builder over kwargs


async def test_conduit_records_are_stored(api_engine: AsyncEngine, migrated_engine: Engine) -> None:
    org = uuid.uuid4()
    sink: GatewayRequestSink = vault.create_gateway_request_repository(api_engine, org)
    first, denied = record(), record(outcome="rate_limited", model=None, first_token_ms=None)
    await sink.write(first)
    await sink.write(denied)
    with migrated_engine.connect() as c:
        rows = c.execute(
            text("SELECT request_id, outcome, model FROM gateway.gateway_request "
                 "WHERE org_id = :o ORDER BY outcome"),
            {"o": org},
        ).all()  # fmt: skip
    assert [(r.request_id, r.outcome, r.model) for r in rows] == [
        (first.request_id, "ok", "served-model"),
        (denied.request_id, "rate_limited", None),
    ]


async def test_naive_time_is_rejected_before_any_query(api_engine: AsyncEngine) -> None:
    repo = vault.create_gateway_request_repository(api_engine, uuid.uuid4())
    with pytest.raises(ValueError, match="timezone-aware"):
        await repo.write(record(started_at=datetime(2026, 12, 15, 10, 0)))  # noqa: DTZ001 - naive on purpose


async def test_storage_errors_raise(api_engine: AsyncEngine) -> None:
    repo = vault.create_gateway_request_repository(api_engine, uuid.uuid4())
    dup = record()
    await repo.write(dup)
    with pytest.raises(DBAPIError):
        await repo.write(dup)
