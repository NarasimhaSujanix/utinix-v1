"""The fake request log behaves like the Postgres adapter and fits Conduit's sink."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from utinix.conduit.ports import GatewayRequestRecord, GatewayRequestSink
from utinix.vault.fakes import FakeGatewayRequestRepository


def record(started_at: datetime | None = None) -> GatewayRequestRecord:
    return GatewayRequestRecord(
        request_id=uuid.uuid4(),
        started_at=started_at or datetime.now(UTC),
        route="general",
        alias="reason",
        model=None,
        user_hmac="k3J9xQ2mT8vW1zYb",
        department=None,
        reserved_tokens=0,
        prompt_tokens=0,
        completion_tokens=0,
        latency_ms=3,
        first_token_ms=None,
        outcome="forbidden",
    )


async def test_fake_stores_rows_and_is_a_conduit_sink() -> None:
    fake = FakeGatewayRequestRepository()
    sink: GatewayRequestSink = fake
    row = record()
    await sink.write(row)
    assert fake.rows == [row]
    with pytest.raises(ValueError, match="duplicate"):
        await sink.write(row)


async def test_fake_rejects_naive_time_and_simulates_outage() -> None:
    fake = FakeGatewayRequestRepository()
    with pytest.raises(ValueError, match="timezone-aware"):
        await fake.write(record(datetime(2026, 12, 15)))  # noqa: DTZ001 - naive on purpose
    fake.broken = True
    with pytest.raises(ConnectionError):
        await fake.write(record())
