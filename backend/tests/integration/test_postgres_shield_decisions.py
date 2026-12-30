"""ShieldDecisionRepository against Postgres: Shield's decisions land in the decision log."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.api.shield_adapters import VaultDecisionSink
from utinix.shield.api import DecisionLogRow, to_log_row
from utinix.shield.ports import DecisionRecord, Outcome, RailMode, Stage
from utinix.vault import api as vault

pytestmark = pytest.mark.integration


def record(**changes: object) -> DecisionRecord:
    base = DecisionRecord(
        datetime.now(UTC), str(uuid.uuid4()), "billing", Stage.INPUT, "harm", "v1.0",
        RailMode.ENFORCE, Outcome.BLOCK, "unsafe", 0.97, 12.5,
    )  # fmt: skip
    return replace(base, **changes)


def stored(engine: Engine, org: uuid.UUID) -> list[tuple[object, ...]]:
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT request_id, stage, rule, action, mode, score, rule_version "
                 "FROM governance.shield_decision WHERE org_id = :o ORDER BY rule"),
            {"o": org},
        ).all()  # fmt: skip
    return [tuple(r) for r in rows]


async def test_shield_decisions_are_stored(
    api_engine: AsyncEngine, migrated_engine: Engine
) -> None:
    org = uuid.uuid4()
    blocked = record()
    passed = record(request_id=blocked.request_id, stage=Stage.OUTPUT, rail="output_safety",
                    mode=RailMode.SHADOW, outcome=Outcome.PASS, score=None)  # fmt: skip
    sink = VaultDecisionSink(vault.create_shield_decision_repository(api_engine, org))
    await sink.record([blocked, passed])
    request = uuid.UUID(blocked.request_id)
    assert stored(migrated_engine, org) == [
        (request, "pre_model", "harm", "block", "enforce", Decimal("0.9700"), "v1.0"),
        (request, "post_model", "output_safety", "log", "log_only", None, "v1.0"),
    ]


async def test_one_call_is_all_or_none(api_engine: AsyncEngine, migrated_engine: Engine) -> None:
    org = uuid.uuid4()
    repo = vault.create_shield_decision_repository(api_engine, org)
    good = to_log_row(record())
    bad = DecisionLogRow(good.at, good.request_id, "pre_model", "harm", "allow", "enforce",  # type: ignore[arg-type] - an action the table refuses
                         None, "v1.0")  # fmt: skip
    with pytest.raises(DBAPIError):
        await repo.write([good, bad])
    assert stored(migrated_engine, org) == []


async def test_bad_rows_are_rejected_before_any_query(api_engine: AsyncEngine) -> None:
    repo = vault.create_shield_decision_repository(api_engine, uuid.uuid4())
    row = to_log_row(record())
    with pytest.raises(ValueError, match="uuid"):
        await repo.write([replace(row, request_id="msg-1")])
    with pytest.raises(ValueError, match="timezone-aware"):
        await repo.write([replace(row, at=datetime(2026, 12, 24, 10, 0))])  # noqa: DTZ001 - naive on purpose


async def test_rows_are_readable_only_by_security_roles_of_their_org(
    api_engine: AsyncEngine,
) -> None:
    org = uuid.uuid4()
    await vault.create_shield_decision_repository(api_engine, org).write([to_log_row(record())])

    async def visible(org_id: uuid.UUID, roles: str) -> int:
        async with api_engine.begin() as c:
            await c.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": str(org_id)})
            await c.execute(text("SELECT set_config('app.user_roles', :r, true)"), {"r": roles})
            count = await c.execute(text("SELECT count(*) FROM governance.shield_decision"))
            return int(count.scalar_one())

    assert await visible(org, "security_admin") == 1
    assert await visible(org, "auditor") == 1
    assert await visible(org, "platform_admin") == 0
    assert await visible(uuid.uuid4(), "security_admin") == 0
