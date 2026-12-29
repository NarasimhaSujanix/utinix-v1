"""Make LiteLLM's teams and keys match the departments (#577, ADR 0033).

Per department ``code``:

- team ``dept-<code>`` for our own models, with its monthly budget;
- team ``dept-<code>-external`` for outside models (Claude), with its own smaller budget, only
  for departments allowed to use them;
- one virtual key per team, alias ``key-<team alias>``.

Idempotent: a second run with the same input changes nothing. Teams it made (metadata
``managed_by: utinix-sync``) that match no department are removed with their keys; teams anyone
else made are never changed, and one holding a name the sync needs stops the run. LiteLLM cannot
show a key again after creating it, so a key is kept when the key file still has it and made
anew when it does not (or when its team had to be created). The keys returned are secrets: the
caller writes them to the key file and never logs them.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from utinix.conduit.ports import LiteLLMAdminPort
from utinix.cortex.ports import LiteLLMTeam

TEAM_PREFIX = "dept-"

type KeyMap = dict[tuple[str, bool], str]  # (department code, external) -> key


@dataclass(frozen=True, slots=True)
class TeamBudget:
    """A team's budget in the proxy's spend unit (rupees, from the catalogue's prices)."""

    max_budget: float
    duration: str = "30d"

    def __post_init__(self) -> None:
        if self.max_budget <= 0:
            raise ValueError("a team budget must be positive")


@dataclass(frozen=True, slots=True)
class _Want:
    code: str
    external: bool
    models: tuple[str, ...]
    budget: TeamBudget


def team_alias(code: str, *, external: bool) -> str:
    return f"{TEAM_PREFIX}{code.casefold()}{'-external' if external else ''}"


def _wanted(  # noqa: PLR0913 - the sync's inputs
    *,
    departments: Collection[str],
    outside: Collection[str],
    internal_models: Sequence[str],
    external_models: Sequence[str],
    internal_budget: TeamBudget,
    external_budget: TeamBudget,
) -> dict[str, _Want]:
    unknown = set(outside) - set(departments)
    if unknown:
        raise ValueError(f"outside-model access for unknown departments: {sorted(unknown)}")
    wanted: dict[str, _Want] = {}
    for code in sorted(departments):
        wanted[team_alias(code, external=False)] = _Want(
            code, external=False, models=tuple(internal_models), budget=internal_budget
        )
        if code in outside:
            wanted[team_alias(code, external=True)] = _Want(
                code, external=True, models=tuple(external_models), budget=external_budget
            )
    return wanted


def _differs(team: LiteLLMTeam, want: _Want) -> bool:
    return (
        sorted(team.models) != sorted(want.models)
        or team.max_budget != want.budget.max_budget
        or team.budget_duration != want.budget.duration
    )


async def sync_department_teams(  # noqa: PLR0913 - keyword-only inputs of one sync run
    admin: LiteLLMAdminPort,
    *,
    departments: Collection[str],
    outside: Collection[str],
    internal_models: Sequence[str],
    external_models: Sequence[str],
    internal_budget: TeamBudget,
    external_budget: TeamBudget,
    known_keys: KeyMap,
) -> KeyMap:
    """Bring the proxy in line; return the key for every team that should exist."""
    wanted = _wanted(
        departments=departments,
        outside=outside,
        internal_models=internal_models,
        external_models=external_models,
        internal_budget=internal_budget,
        external_budget=external_budget,
    )
    teams = [t for t in await admin.teams() if t.alias.startswith(TEAM_PREFIX)]
    foreign = sorted(t.alias for t in teams if not t.managed and t.alias in wanted)
    if foreign:
        # Someone made a team with a name the sync needs; never take it over or duplicate it.
        raise ValueError(f"teams not made by the sync use the names it needs: {foreign}")
    existing = {t.alias: t for t in teams if t.managed}  # never change a team someone else made

    keys: KeyMap = {}
    for alias, want in wanted.items():
        team = existing.get(alias)
        created = team is None
        if team is None:
            team_id = await admin.create_team(
                alias, want.models, want.budget.max_budget, want.budget.duration
            )
        else:
            team_id = team.team_id
            if _differs(team, want):
                await admin.update_team(
                    team_id, want.models, want.budget.max_budget, want.budget.duration
                )
        slot = (want.code, want.external)
        known = known_keys.get(slot)
        if known is not None and not created:
            keys[slot] = known
            continue
        key_alias = f"key-{alias}"
        await admin.delete_keys([key_alias])  # a key the file lost can never be read back
        keys[slot] = await admin.create_key(team_id, key_alias)

    stale = [team for alias, team in existing.items() if alias not in wanted]
    if stale:
        await admin.delete_keys([f"key-{team.alias}" for team in stale])
        await admin.delete_teams([team.team_id for team in stale])
    return keys
