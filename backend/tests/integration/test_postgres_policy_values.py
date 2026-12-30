"""`policy.get("gateway.limits", scope)` on real Postgres (AD-GW-11): values set by an applied
four-eyes ChangeRequest are read back for their org and scope only, and fail closed otherwise.
That `utinix_api` cannot write `policy_value` itself is probed in `test_governance_schema.py`."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.policy.api import GATEWAY_LIMITS, PolicyReader, PolicyValueInvalid, PolicyValueMissing
from utinix.vault import api as vault

pytestmark = pytest.mark.integration

PROPOSER, APPROVER = uuid.uuid4(), uuid.uuid4()
LIMITS = {
    "user_tokens_per_minute": 60_000,
    "user_burst_tokens": 20_000,
    "department_tokens_per_minute": 600_000,
    "department_burst_tokens": 200_000,
    "user_requests_per_minute": 30,
}


def apply_change(engine: Engine, org: uuid.UUID, scope: str, after: object) -> None:
    """Propose, approve (another admin) and apply, as `utinix_api`: the only write path (I-9)."""
    context = text("SELECT ops.set_request_context(:o, :u, '{}', '{platform_admin}')")
    with engine.begin() as c:
        c.execute(text("SET LOCAL ROLE utinix_api"))
        c.execute(context, {"o": org, "u": PROPOSER})
        cr = c.execute(
            text("INSERT INTO governance.change_request (org_id, kind, target_ref, scope, diff, "
                 "proposer_id, reason) VALUES (:o, 'gateway_limits', :k, :s, :d, :p, "
                 "'Department token budget') RETURNING id"),
            {"o": org, "k": GATEWAY_LIMITS, "s": scope, "d": json.dumps({"after": after}),
             "p": PROPOSER},
        ).scalar_one()  # fmt: skip
        c.execute(context, {"o": org, "u": APPROVER})
        c.execute(
            text("INSERT INTO governance.change_approval (change_request_id, org_id, "
                 "approver_id, role, decision) VALUES (:c, :o, :u, 'platform_admin', 'approve')"),
            {"c": cr, "o": org, "u": APPROVER},
        )  # fmt: skip
        c.execute(text("SELECT governance.apply_change_request(:c)"), {"c": cr})


def reader(api_engine: AsyncEngine, org: uuid.UUID) -> PolicyReader:
    return PolicyReader(vault.create_policy_value_reader(api_engine, org))


async def test_applied_limits_are_read_for_their_scope(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org = uuid.uuid4()
    apply_change(migrated_engine, org, "department:billing", LIMITS)
    policy = reader(api_engine, org)
    assert await policy.get(GATEWAY_LIMITS, "department:billing") == LIMITS
    with pytest.raises(PolicyValueMissing):
        await policy.get(GATEWAY_LIMITS, "department:unassigned")


async def test_another_orgs_values_are_invisible(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    org, other = uuid.uuid4(), uuid.uuid4()
    apply_change(migrated_engine, org, "department:billing", LIMITS)
    values = vault.create_policy_value_reader(api_engine, other)
    assert await values.read(GATEWAY_LIMITS, "department:billing") is None
    with pytest.raises(PolicyValueMissing):
        await reader(api_engine, other).get(GATEWAY_LIMITS, "department:billing")


async def test_a_malformed_applied_value_fails_closed(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    """Applied through a ChangeRequest but not in Conduit's shape (each shape is in the unit
    tests): refused on read, so Conduit fails closed instead of guessing a limit."""
    org = uuid.uuid4()
    apply_change(migrated_engine, org, "department:billing", {**LIMITS, "user_burst_tokens": "x"})
    with pytest.raises(PolicyValueInvalid):
        await reader(api_engine, org).get(GATEWAY_LIMITS, "department:billing")
