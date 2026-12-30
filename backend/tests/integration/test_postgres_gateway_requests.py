"""GatewayRequestRepository against Postgres: Conduit's records land in the request log."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.conduit.ports import GatewayRequestRecord, GatewayRequestSink
from utinix.vault import api as vault
from utinix.vault import ports as vault_ports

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


async def test_the_chat_message_id_is_stored(
    api_engine: AsyncEngine, migrated_engine: Engine
) -> None:
    """#560: traces join a chat answer to its model calls by this id."""
    org, message_id = uuid.uuid4(), uuid.uuid4()
    sink: GatewayRequestSink = vault.create_gateway_request_repository(api_engine, org)
    with_id, without = record(message_id=message_id), record()
    await sink.write(with_id)
    await sink.write(without)
    with migrated_engine.connect() as c:
        found = c.execute(
            text("SELECT request_id, message_id FROM gateway.gateway_request WHERE org_id = :o"),
            {"o": org},
        ).all()
    rows = {r.request_id: r.message_id for r in found}
    assert rows == {with_id.request_id: message_id, without.request_id: None}


async def test_provider_cost_and_call_id_are_stored(
    api_engine: AsyncEngine, migrated_engine: Engine
) -> None:
    """ADR 0033 (#579): a call through LiteLLM keeps its call id; the direct engine has none."""
    org = uuid.uuid4()
    sink = vault.create_gateway_request_repository(api_engine, org)
    proxied = record(provider="anthropic", cost_inr=0.0042, litellm_call_id="chatcmpl-7f3a9c")
    direct = record(provider="local", cost_inr=None, litellm_call_id=None)
    await sink.write(proxied)
    await sink.write(direct)
    with migrated_engine.connect() as c:
        rows = c.execute(
            text("SELECT request_id, provider, cost_inr, litellm_call_id "
                 "FROM gateway.gateway_request WHERE org_id = :o ORDER BY provider"),
            {"o": org},
        ).all()  # fmt: skip
    assert [(r.request_id, r.provider, r.litellm_call_id) for r in rows] == [
        (proxied.request_id, "anthropic", "chatcmpl-7f3a9c"),
        (direct.request_id, "local", None),
    ]
    assert float(rows[0].cost_inr) == 0.0042
    assert rows[1].cost_inr is None


@pytest.mark.parametrize(
    "bad",
    [
        {"litellm_call_id": "bad id; drop"},
        {"provider": "Anthropic Inc"},
        {"cost_inr": -1.0},
    ],
)
async def test_malformed_provider_cost_or_call_id_is_refused(
    api_engine: AsyncEngine, bad: dict[str, object]
) -> None:
    repo = vault.create_gateway_request_repository(api_engine, uuid.uuid4())
    with pytest.raises(DBAPIError, match="check"):
        await repo.write(record(**bad))


# ---- the admin reader (#622) -----------------------------------------------------------------


def _caller(org: uuid.UUID, *roles: str) -> vault_ports.Caller:
    return vault_ports.Caller(org_id=org, user_id=uuid.uuid4(), roles=frozenset(roles))


async def test_the_reader_shows_the_log_newest_first_to_a_platform_admin(
    api_engine: AsyncEngine,
) -> None:
    org = uuid.uuid4()
    sink = vault.create_gateway_request_repository(api_engine, org)
    now = datetime.now(UTC)
    old, new = record(started_at=now - timedelta(minutes=5)), record(started_at=now)
    await sink.write(old)
    await sink.write(new)
    reader = vault.create_gateway_request_reader(api_engine)
    window = vault_ports.GatewayRequestQuery(
        since=now - timedelta(hours=1), until=now + timedelta(seconds=1)
    )
    rows = await reader.page(_caller(org, "platform_admin"), window)
    assert [r.request_id for r in rows] == [new.request_id, old.request_id]
    after = await reader.page(
        _caller(org, "platform_admin"),
        vault_ports.GatewayRequestQuery(
            since=window.since, until=window.until, after=(new.started_at, new.request_id)
        ),
    )
    assert [r.request_id for r in after] == [old.request_id]


async def test_the_reader_shows_nothing_to_other_roles_or_organisations(
    api_engine: AsyncEngine,
) -> None:
    org = uuid.uuid4()
    await vault.create_gateway_request_repository(api_engine, org).write(record())
    reader = vault.create_gateway_request_reader(api_engine)
    now = datetime.now(UTC)
    window = vault_ports.GatewayRequestQuery(
        since=now - timedelta(hours=1), until=now + timedelta(seconds=1)
    )
    assert await reader.page(_caller(org, "security_admin"), window) == []
    assert await reader.page(_caller(uuid.uuid4(), "platform_admin"), window) == []


async def test_the_reader_finds_one_row_by_id_only_for_roles_that_see_the_log(
    api_engine: AsyncEngine,
) -> None:
    org = uuid.uuid4()
    row = record()
    await vault.create_gateway_request_repository(api_engine, org).write(row)
    reader = vault.create_gateway_request_reader(api_engine)
    found = await reader.one(_caller(org, "platform_admin"), row.request_id)
    assert found is not None
    assert (found.request_id, found.alias, found.prompt_tokens) == (row.request_id, "reason", 900)
    assert await reader.one(_caller(org, "platform_admin"), uuid.uuid4()) is None
    assert await reader.one(_caller(org, "security_admin"), row.request_id) is None
    assert await reader.one(_caller(uuid.uuid4(), "platform_admin"), row.request_id) is None


async def test_the_reader_totals_by_alias_with_percentiles(api_engine: AsyncEngine) -> None:
    org = uuid.uuid4()
    sink = vault.create_gateway_request_repository(api_engine, org)
    for latency in (100, 200, 3000):
        await sink.write(record(latency_ms=latency))
    await sink.write(record(alias="swift", outcome="rate_limited", first_token_ms=None))
    reader = vault.create_gateway_request_reader(api_engine)
    now = datetime.now(UTC)
    groups = await reader.totals(
        _caller(org, "auditor"), now - timedelta(hours=1), now + timedelta(seconds=1), "alias"
    )
    by = {g.alias: g for g in groups}
    assert by["reason"].requests == 3
    assert by["reason"].prompt_tokens == 2700
    assert by["reason"].p50_latency_ms == 200
    assert by["reason"].p95_latency_ms == 3000
    assert by["swift"].p95_first_token_ms is None


async def test_the_reader_totals_by_india_hour_with_the_newest_request(
    api_engine: AsyncEngine,
) -> None:
    org = uuid.uuid4()
    sink = vault.create_gateway_request_repository(api_engine, org)
    # Ten past the hour, two hours ago: inside this month's partition, hour key in India time.
    late = (datetime.now(UTC) - timedelta(hours=2)).replace(minute=10, second=0, microsecond=0)
    india_hour = (late + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%dT%H")
    await sink.write(record(started_at=late))
    await sink.write(record(started_at=late + timedelta(minutes=5)))
    reader = vault.create_gateway_request_reader(api_engine)
    groups = await reader.totals(
        _caller(org, "platform_admin"), late - timedelta(hours=1), late + timedelta(hours=1), "hour"
    )
    assert [(g.key, g.requests) for g in groups] == [(india_hour, 2)]
    assert groups[0].last_started_at == late + timedelta(minutes=5)
