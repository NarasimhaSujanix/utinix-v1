"""The LiteLLM admin client on httpx.MockTransport: no network, no proxy (#577)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from utinix.cortex.litellm_admin import LiteLLMAdminClient, LiteLLMAdminError
from utinix.cortex.ports import LiteLLMTeam

URL = "http://172.30.27.10:4000"


def client(handler: Any) -> LiteLLMAdminClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return LiteLLMAdminClient(URL, "sk-master", http=http)


async def test_calls_carry_the_master_key_and_the_documented_bodies() -> None:
    seen: list[tuple[str, str, str | None, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, request.headers.get("authorization"), body))
        if request.url.path == "/team/new":
            return httpx.Response(200, json={"team_id": "t-1", "team_alias": "dept-hr"})
        if request.url.path == "/key/generate":
            return httpx.Response(200, json={"key": "sk-hr"})
        return httpx.Response(200, json={})

    admin = client(handler)
    assert await admin.create_team("dept-hr", ["qwen-reason"], 5000.0, "30d") == "t-1"
    assert await admin.create_key("t-1", "key-dept-hr") == "sk-hr"
    await admin.delete_teams(["t-1"])

    assert all(auth == "Bearer sk-master" for _, _, auth, _ in seen)
    assert seen[0][3]["max_budget"] == 5000.0
    assert seen[0][3]["budget_duration"] == "30d"
    assert seen[0][3]["metadata"] == {"managed_by": "utinix-sync"}
    # No model list on the key: it follows the team's, so a model change needs no new key.
    assert seen[1][3] == {"team_id": "t-1", "key_alias": "key-dept-hr"}
    assert seen[2][1:4:2] == ("/team/delete", {"team_ids": ["t-1"]})


@pytest.mark.parametrize("wrapped", [False, True])
async def test_team_list_reads_both_answer_shapes(wrapped: bool) -> None:
    teams = [
        {
            "team_id": "t-1",
            "team_alias": "dept-hr",
            "models": ["qwen-reason"],
            "max_budget": 50,
            "metadata": {"managed_by": "utinix-sync"},
        },
        {"team_id": "t-3", "team_alias": "dept-pilot", "metadata": {"owner": "ops"}},
        {"team_id": "t-2"},  # no alias: skipped
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json={"teams": teams} if wrapped else teams)

    assert await client(handler).teams() == [
        LiteLLMTeam("t-1", "dept-hr", ("qwen-reason",), 50.0, None, managed=True),
        LiteLLMTeam("t-3", "dept-pilot", (), None, None),  # someone else's team
    ]


async def test_a_refusal_keeps_only_the_status_never_the_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(401, json={"error": "bad key sk-master"})

    with pytest.raises(LiteLLMAdminError) as info:
        await client(handler).teams()
    assert "401" in str(info.value)
    assert "sk-master" not in str(info.value)


async def test_deleting_a_key_that_is_not_there_is_fine() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(404, json={})

    await client(handler).delete_keys(["key-dept-hr"])


def test_the_client_needs_the_master_key() -> None:
    with pytest.raises(ValueError, match="master key"):
        LiteLLMAdminClient(URL, "")
