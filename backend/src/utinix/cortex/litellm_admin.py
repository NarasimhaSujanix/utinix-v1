"""The LiteLLM proxy's admin API, for the department team and key sync (#577, ADR 0033).

Only the sync job holds the master key and calls this; the API never does. Endpoints and
fields as in LiteLLM 1.112 (``/team/list``, ``/team/new``, ``/team/update``, ``/team/delete``,
``/key/generate``, ``/key/delete``). Request and response bodies are never logged: they carry
the keys.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast

import httpx

from utinix.cortex.errors import CortexError, ModelUnavailable
from utinix.cortex.ports import LiteLLMTeam

_TIMEOUT = httpx.Timeout(10.0, connect=2.0)
MANAGED_BY = "utinix-sync"  # team metadata: the sync made this team and may change it


class LiteLLMAdminError(CortexError):
    """The proxy's admin API refused or answered in an unexpected shape. Only the status and
    the endpoint are kept: the body may hold a key."""


def _team(raw: object) -> LiteLLMTeam | None:
    if not isinstance(raw, dict):
        return None
    fields = cast(dict[str, Any], raw)
    team_id, alias = fields.get("team_id"), fields.get("team_alias")
    if not isinstance(team_id, str) or not isinstance(alias, str):
        return None
    models = fields.get("models")
    budget = fields.get("max_budget")
    duration = fields.get("budget_duration")
    meta = fields.get("metadata")
    return LiteLLMTeam(
        team_id=team_id,
        alias=alias,
        models=tuple(m for m in cast(list[object], models) if isinstance(m, str))
        if isinstance(models, list)
        else (),
        max_budget=float(budget) if isinstance(budget, int | float) else None,
        budget_duration=duration if isinstance(duration, str) else None,
        managed=isinstance(meta, dict)
        and cast(dict[str, object], meta).get("managed_by") == MANAGED_BY,
    )


class LiteLLMAdminClient:
    """Implements Conduit's ``LiteLLMAdminPort`` over HTTP, with the master key."""

    def __init__(self, url: str, master_key: str, *, http: httpx.AsyncClient | None = None) -> None:
        if not master_key:
            raise ValueError("the LiteLLM admin client needs the master key")
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {master_key}"}
        self._http = http or httpx.AsyncClient(timeout=_TIMEOUT)
        self._owns_http = http is None

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> object:
        try:
            response = await self._http.request(
                method, f"{self._url}{path}", json=body, headers=self._headers, timeout=_TIMEOUT
            )
        except httpx.HTTPError as exc:
            raise ModelUnavailable(f"litellm admin {path}: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise LiteLLMAdminError(f"litellm admin {path} answered HTTP {response.status_code}")
        try:
            return cast(object, response.json())
        except ValueError as exc:
            raise LiteLLMAdminError(f"litellm admin {path}: response is not JSON") from exc

    async def teams(self) -> list[LiteLLMTeam]:
        payload = await self._call("GET", "/team/list")
        if isinstance(payload, dict):  # some versions wrap the list
            payload = cast(dict[str, object], payload).get("teams")
        if not isinstance(payload, list):
            raise LiteLLMAdminError("litellm admin /team/list: not a list of teams")
        return [team for raw in cast(list[object], payload) if (team := _team(raw)) is not None]

    async def create_team(
        self, alias: str, models: Sequence[str], max_budget: float, budget_duration: str
    ) -> str:
        body = {
            "team_alias": alias,
            "models": list(models),
            "max_budget": max_budget,
            "budget_duration": budget_duration,
            "metadata": {"managed_by": MANAGED_BY},
        }
        team = _team(await self._call("POST", "/team/new", body))
        if team is None:
            raise LiteLLMAdminError("litellm admin /team/new: no team in the answer")
        return team.team_id

    async def update_team(
        self, team_id: str, models: Sequence[str], max_budget: float, budget_duration: str
    ) -> None:
        body = {
            "team_id": team_id,
            "models": list(models),
            "max_budget": max_budget,
            "budget_duration": budget_duration,
        }
        await self._call("POST", "/team/update", body)

    async def delete_teams(self, team_ids: Sequence[str]) -> None:
        if team_ids:
            await self._call("POST", "/team/delete", {"team_ids": list(team_ids)})

    async def create_key(self, team_id: str, alias: str) -> str:
        """A key on ``team_id`` with no model list of its own: it follows the team's, so a model
        change on the team needs no new key."""
        body = {"team_id": team_id, "key_alias": alias}
        payload = await self._call("POST", "/key/generate", body)
        key = cast(dict[str, object], payload).get("key") if isinstance(payload, dict) else None
        if not isinstance(key, str) or not key:
            raise LiteLLMAdminError("litellm admin /key/generate: no key in the answer")
        return key

    async def delete_keys(self, aliases: Sequence[str]) -> None:
        """Delete keys by alias. An alias with no key is not an error (LiteLLM answers 404)."""
        for alias in aliases:
            try:
                await self._call("POST", "/key/delete", {"key_aliases": [alias]})
            except LiteLLMAdminError as exc:
                if "HTTP 404" not in str(exc):
                    raise
