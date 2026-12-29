"""The department team and key sync against a fake LiteLLM admin (#577): no network."""

from __future__ import annotations

from typing import Any

import pytest

from utinix.conduit.api import KeyMap, TeamBudget, sync_department_teams
from utinix.conduit.fakes import FakeLiteLLMAdmin
from utinix.cortex.ports import LiteLLMTeam

INTERNAL = TeamBudget(5000.0)
EXTERNAL = TeamBudget(1000.0)


async def run(admin: FakeLiteLLMAdmin, known: KeyMap | None = None, **change: Any) -> KeyMap:
    args: dict[str, Any] = {
        "departments": ["Billing", "HR"],
        "outside": ["Billing"],
        "internal_models": ["qwen-reason"],
        "external_models": ["claude"],
        "internal_budget": INTERNAL,
        "external_budget": EXTERNAL,
        "known_keys": known or {},
    } | change
    return await sync_department_teams(admin, **args)


def aliases(admin: FakeLiteLLMAdmin) -> dict[str, tuple[tuple[str, ...], float | None]]:
    return {t.alias: (t.models, t.max_budget) for t in admin.teams_by_id.values()}


async def test_a_first_run_makes_one_team_and_key_per_department_and_access() -> None:
    admin = FakeLiteLLMAdmin()
    keys = await run(admin)

    assert aliases(admin) == {
        "dept-billing": (("qwen-reason",), 5000.0),
        "dept-billing-external": (("claude",), 1000.0),
        "dept-hr": (("qwen-reason",), 5000.0),  # HR may not use Claude: no external team
    }
    assert set(keys) == {("Billing", False), ("Billing", True), ("HR", False)}
    assert sorted(admin.keys) == ["key-dept-billing", "key-dept-billing-external", "key-dept-hr"]


async def test_a_second_run_changes_nothing() -> None:
    admin = FakeLiteLLMAdmin()
    keys = await run(admin)
    writes = admin.writes

    assert await run(admin, keys) == keys
    assert admin.writes == writes


async def test_a_new_budget_updates_the_team_and_keeps_its_key() -> None:
    admin = FakeLiteLLMAdmin()
    keys = await run(admin)
    again = await run(admin, keys, internal_budget=TeamBudget(8000.0))

    assert aliases(admin)["dept-hr"] == (("qwen-reason",), 8000.0)
    assert again == keys


async def test_a_key_the_file_lost_is_made_anew() -> None:
    admin = FakeLiteLLMAdmin()
    keys = await run(admin)
    lost = {slot: key for slot, key in keys.items() if slot != ("HR", False)}
    again = await run(admin, lost)

    assert again[("HR", False)] != keys[("HR", False)]
    assert admin.keys["key-dept-hr"][1] == again[("HR", False)]


async def test_a_removed_department_and_withdrawn_access_lose_their_teams_and_keys() -> None:
    admin = FakeLiteLLMAdmin()
    keys = await run(admin)
    again = await run(admin, keys, departments=["Billing"], outside=[])

    assert aliases(admin) == {"dept-billing": (("qwen-reason",), 5000.0)}
    assert set(admin.keys) == {"key-dept-billing"}
    assert set(again) == {("Billing", False)}


async def test_teams_not_made_by_the_sync_are_left_alone() -> None:
    admin = FakeLiteLLMAdmin()
    admin.teams_by_id["t-ops"] = LiteLLMTeam("t-ops", "ops-team", ("qwen-reason",), None, None)
    await run(admin)
    assert "ops-team" in aliases(admin)


async def test_a_dept_team_someone_else_made_is_never_deleted() -> None:
    """Review of #632: only teams the sync made (metadata managed_by) are removed."""
    admin = FakeLiteLLMAdmin()
    admin.teams_by_id["t-pilot"] = LiteLLMTeam("t-pilot", "dept-finance-pilot", (), None, None)
    await run(admin)
    assert "dept-finance-pilot" in aliases(admin)


async def test_a_foreign_team_with_a_name_the_sync_needs_stops_the_run() -> None:
    admin = FakeLiteLLMAdmin()
    admin.teams_by_id["t-x"] = LiteLLMTeam("t-x", "dept-billing", ("other",), None, None)
    with pytest.raises(ValueError, match="not made by the sync"):
        await run(admin)
    assert admin.writes == 0
    assert aliases(admin) == {"dept-billing": (("other",), None)}


async def test_outside_access_for_an_unknown_department_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown departments"):
        await run(FakeLiteLLMAdmin(), outside=["Legal"])


def test_a_budget_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        TeamBudget(0)
