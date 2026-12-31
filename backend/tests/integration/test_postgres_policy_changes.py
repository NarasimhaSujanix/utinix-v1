"""`PolicyChanges` (I-9, #779): the same rules on Postgres and on the fake."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine

from utinix.vault import api as vault
from utinix.vault.fakes import FakePolicyChanges
from utinix.vault.ports import Caller, PolicyChange, PolicyChanges, PolicyChangeStale

pytestmark = pytest.mark.integration

KEY = "shield.custom_patterns"
SET = {"patterns": [{"id": "employee_id", "regex": r"EMP\d{6}\u0000", "should_match": ["EMP1"]}]}


def admin(org: UUID, *roles: str) -> Caller:
    return Caller(org, uuid4(), frozenset(roles or ("security_admin",)))


@pytest.fixture(params=["postgres", "fake"])
def changes(request: pytest.FixtureRequest) -> PolicyChanges:
    if request.param == "fake":
        return FakePolicyChanges()
    return vault.create_policy_changes(request.getfixturevalue("api_engine"))


async def propose(
    changes: PolicyChanges, who: Caller, value: object = SET, base: int = 0
) -> PolicyChange:
    return await changes.propose(
        who, KEY, value, base_version=base, reason="Staff ids", approver_role="security_admin"
    )


async def test_a_second_admin_makes_it_live_and_it_is_read_without_a_person(
    changes: PolicyChanges,
) -> None:
    org = uuid4()
    first, second = admin(org), admin(org)
    assert await changes.current(org, KEY) is None
    change = await propose(changes, first)
    assert await changes.current(org, KEY) is None, "a proposal changes nothing"
    assert [c.id for c in await changes.waiting(second, KEY)] == [change.id]

    with pytest.raises(PermissionError, match="proposer"):
        await changes.approve(first, change.id)
    done = await changes.approve(second, change.id)
    assert (done.live.version, done.live.value, done.proposer_id) == (1, SET, first.user_id)
    assert await changes.current(org, KEY) == done.live
    assert await changes.waiting(second, KEY) == []
    with pytest.raises(LookupError):
        await changes.approve(second, change.id)


async def test_a_change_made_from_an_older_version_never_undoes_a_newer_one(
    changes: PolicyChanges,
) -> None:
    org = uuid4()
    one, two = admin(org), admin(org)
    a, b = await propose(changes, one, ["a"]), await propose(changes, one, ["b"])
    await changes.approve(two, a.id)
    assert [c.stale for c in await changes.waiting(two, KEY)] == [True]
    with pytest.raises(PolicyChangeStale) as stale:
        await changes.approve(two, b.id)
    assert stale.value.live == 1
    with pytest.raises(PolicyChangeStale):
        await propose(changes, one, ["b"], base=0)
    await changes.approve(two, (await propose(changes, one, ["a", "b"], base=1)).id)
    past = await changes.history(two, KEY)
    assert [(v.version, v.value) for v in past] == [(2, ["a", "b"]), (1, ["a"])]
    assert [v.version for v in await changes.history(two, KEY, limit=1)] == [2]


async def test_two_approvals_at_the_same_moment_apply_only_one(changes: PolicyChanges) -> None:
    org = uuid4()
    one, two = admin(org), admin(org)
    made = [await propose(changes, one, [n]) for n in range(4)]
    results = await asyncio.gather(
        *(changes.approve(two, c.id) for c in made), return_exceptions=True
    )
    assert sum(isinstance(r, PolicyChangeStale) for r in results) == 3
    live = await changes.current(org, KEY)
    assert live is not None
    assert live.version == 1


async def test_who_may_propose_see_approve_and_reject(changes: PolicyChanges) -> None:
    org = uuid4()
    one = admin(org)
    change = await propose(changes, one)
    member, other_org = admin(org, "member"), admin(uuid4())
    with pytest.raises(PermissionError):
        await propose(changes, member)
    with pytest.raises(PermissionError):
        await propose(changes, replace(one, user_id=None))
    for stranger in (member, other_org):
        assert await changes.waiting(stranger, KEY) == []
        with pytest.raises(LookupError):
            await changes.approve(stranger, change.id)
        with pytest.raises(LookupError):
            await changes.reject(stranger, change.id)
    for decide in (changes.approve, changes.reject):
        with pytest.raises(PermissionError, match="security_admin"):
            await decide(admin(org, "platform_admin"), change.id)
    assert len(await changes.waiting(admin(org, "auditor"), KEY)) == 1

    await changes.reject(one, change.id)  # taken back
    again = await propose(changes, one)
    await changes.reject(admin(org), again.id)
    with pytest.raises(LookupError):
        await changes.approve(admin(org), again.id)
    assert await changes.current(org, KEY) is None
    assert await changes.history(one, KEY) == []


@pytest.mark.parametrize("value", ["a\x00b", "\ud800", float("nan"), {1, 2}, "x" * 131_072])
async def test_a_value_that_cannot_be_stored_is_refused_without_naming_it(
    changes: PolicyChanges, value: object
) -> None:
    with pytest.raises(ValueError, match="a policy value is") as refused:
        await propose(changes, admin(uuid4()), value)
    assert refused.value.__cause__ is None


async def test_the_audit_row_carries_no_expression_or_example(
    migrated_engine: Engine, api_engine: AsyncEngine
) -> None:
    changes, org = vault.create_policy_changes(api_engine), uuid4()
    change = await propose(changes, admin(org))
    await changes.approve(admin(org), change.id)
    with migrated_engine.begin() as conn:
        # The migrator owns the table, and forced RLS binds it too.
        conn.execute(text("SET LOCAL ROLE utinix_worker"))
        conn.execute(text("SELECT ops.set_request_context(:o, NULL, '{}', '{}')"), {"o": org})
        rows = conn.execute(text("SELECT topic, payload FROM ops.outbox WHERE org_id = :o"),
                            {"o": org}).all()  # fmt: skip
    assert [r.topic for r in rows] == ["audit.change_request_applied"]
    assert rows[0].payload["version"] == 1
    assert "EMP" not in json.dumps(rows[0].payload)
