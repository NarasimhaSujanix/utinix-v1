"""`/api/v1/artifacts` and the `artifacts` capability, through the fake repository.

The capability is false when the services wire has no ArtifactRepository; it is true when
one is wired. The read routes 503 when off, and return the caller's own artifacts through
RLS (I-5) when on. Identity never comes from a body or a query (I-2).
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any
from uuid import UUID, uuid4

import httpx

from tests.unit.test_api_chat import ORG, services
from utinix.api.app import create_app
from utinix.api.dev_identity import Principal
from utinix.api.wiring import ChatServices
from utinix.contracts.text import MaskedText
from utinix.vault.fakes import FakeArtifactRepository, FakeConversations
from utinix.vault.ports import ArtifactType, NewArtifact


async def _with_artifacts(
    *, enabled: bool = True, store: FakeConversations | None = None
) -> ChatServices:
    base = await services()
    store = store if store is not None else FakeConversations()
    return dataclasses.replace(
        base,
        chats=store,
        messages=store,
        artifacts=FakeArtifactRepository() if enabled else None,
    )


def _app_for(chat: ChatServices) -> httpx.ASGITransport:
    return httpx.ASGITransport(app=create_app(chat))


async def _get(chat: ChatServices, path: str) -> httpx.Response:
    async with httpx.AsyncClient(transport=_app_for(chat), base_url="http://test") as client:
        return await client.get(path)


async def _seed(
    services_: ChatServices, title: str = "Draft", artifact_type: ArtifactType = "Document"
) -> UUID:
    """Create one chat + one artifact for the dev principal, return the artifact id."""
    assert services_.chats is not None
    assert services_.artifacts is not None
    principal = services_.principal
    assert principal is not None
    who = services_.requester_for(principal)
    chat_id = await services_.chats.create(who)
    stored = await services_.artifacts.create(
        who,
        NewArtifact(
            chat_id=chat_id,
            message_id=UUID(int=1),
            type=artifact_type,
            title=MaskedText(title),
            body=MaskedText("# Hello\n\nA line."),
            citations=(),
        ),
    )
    return stored.id


# --- capability flag --------------------------------------------------------


async def test_capabilities_says_artifacts_off_when_not_wired() -> None:
    chat = await _with_artifacts(enabled=False)
    response = await _get(chat, "/api/v1/capabilities")
    assert response.status_code == 200
    assert response.json() == {"artifacts": False}
    assert response.headers.get("cache-control") == "no-store"


async def test_capabilities_says_artifacts_on_when_wired() -> None:
    chat = await _with_artifacts()
    response = await _get(chat, "/api/v1/capabilities")
    assert response.status_code == 200
    assert response.json() == {"artifacts": True}


# --- list / get / versions when the capability is off -----------------------


async def test_list_artifacts_503_when_capability_off() -> None:
    chat = await _with_artifacts(enabled=False)
    response = await _get(chat, "/api/v1/artifacts")
    assert response.status_code == 503
    assert response.json()["code"] == "artifacts_unavailable"


async def test_get_artifact_503_when_capability_off() -> None:
    chat = await _with_artifacts(enabled=False)
    response = await _get(chat, f"/api/v1/artifacts/{uuid4()}")
    assert response.status_code == 503


# --- list / get / versions when the capability is on ------------------------


async def test_list_artifacts_returns_mine() -> None:
    chat = await _with_artifacts()
    artifact_id = await _seed(chat)
    response = await _get(chat, "/api/v1/artifacts")
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    assert [item["id"] for item in body["items"]] == [str(artifact_id)]
    assert body["items"][0]["type"] == "Document"
    assert body["items"][0]["title"] == "Draft"


async def test_list_artifacts_pages_newest_first() -> None:
    # The route no longer accepts a ``limit`` override (the contract doesn't list one), so
    # seed one past the default page to trigger a cursor. Newest first = reverse-insert.
    chat = await _with_artifacts()
    ids = [await _seed(chat, title=f"Draft {i}") for i in range(51)]
    response = await _get(chat, "/api/v1/artifacts")
    body = response.json()
    assert body["items"][0]["id"] == str(ids[-1])
    assert body["items"][-1]["id"] == str(ids[1])
    assert "nextCursor" in body


async def test_list_artifacts_requires_a_session() -> None:
    chat = await _with_artifacts()
    chat = dataclasses.replace(chat, principal=None)
    response = await _get(chat, "/api/v1/artifacts")
    assert response.status_code == 401


async def test_list_artifacts_ignores_a_scope_other_than_mine() -> None:
    # I-5: shared and published need I-10 tokens; the route answers with an empty list for
    # anything other than "mine" rather than hinting at the other scopes' shape.
    chat = await _with_artifacts()
    await _seed(chat)
    response = await _get(chat, "/api/v1/artifacts?scope=published")
    assert response.status_code == 200
    assert response.json()["items"] == []


async def test_get_artifact_returns_metadata_and_body() -> None:
    chat = await _with_artifacts()
    artifact_id = await _seed(chat)
    response = await _get(chat, f"/api/v1/artifacts/{artifact_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(artifact_id)
    assert body["type"] == "Document"
    assert body["title"] == "Draft"
    assert body["versions"] == 1
    # MR-37: the server never stores HTML; the field stays empty.
    assert body["html"] == ""
    assert body["code"] == "# Hello\n\nA line."


async def test_get_artifact_404_for_unknown_id() -> None:
    chat = await _with_artifacts()
    response = await _get(chat, f"/api/v1/artifacts/{uuid4()}")
    assert response.status_code == 404


async def test_get_artifact_404_for_malformed_id() -> None:
    chat = await _with_artifacts()
    response = await _get(chat, "/api/v1/artifacts/not-a-uuid")
    assert response.status_code == 404


async def test_get_artifact_cross_user_is_404_not_a_leak() -> None:
    # I-5: another user cannot distinguish "not mine" from "does not exist".
    chat = await _with_artifacts()
    artifact_id = await _seed(chat)
    bob = Principal("user-bob", ORG, frozenset({"billing"}))
    chat = dataclasses.replace(chat, principal=bob)
    response = await _get(chat, f"/api/v1/artifacts/{artifact_id}")
    assert response.status_code == 404


async def test_get_artifact_404_for_unknown_version() -> None:
    chat = await _with_artifacts()
    artifact_id = await _seed(chat)
    response = await _get(chat, f"/api/v1/artifacts/{artifact_id}?version=9")
    assert response.status_code == 404


async def test_get_artifact_400_for_bad_version() -> None:
    chat = await _with_artifacts()
    artifact_id = await _seed(chat)
    response = await _get(chat, f"/api/v1/artifacts/{artifact_id}?version=0")
    assert response.status_code == 400


async def test_list_artifact_versions_returns_versions_newest_first() -> None:
    chat = await _with_artifacts()
    artifact_id = await _seed(chat)
    response = await _get(chat, f"/api/v1/artifacts/{artifact_id}/versions")
    assert response.status_code == 200
    rows = response.json()
    assert isinstance(rows, list)
    assert rows[0]["version"] == 1
    assert "at" in rows[0]
    assert "by" in rows[0]


async def test_list_artifact_versions_cross_user_is_empty() -> None:
    chat = await _with_artifacts()
    artifact_id = await _seed(chat)
    bob = Principal("user-bob", ORG, frozenset({"billing"}))
    chat = dataclasses.replace(chat, principal=bob)
    response = await _get(chat, f"/api/v1/artifacts/{artifact_id}/versions")
    assert response.status_code == 200
    assert response.json() == []


async def test_list_artifacts_bad_cursor_is_400() -> None:
    chat = await _with_artifacts()
    response = await _get(chat, "/api/v1/artifacts?cursor=not-a-uuid")
    assert response.status_code == 400


async def test_list_artifacts_filters_by_type_so_code_query_hides_documents() -> None:
    # The contract exposes ``type``; the route now filters, not silently accepts.
    chat = await _with_artifacts()
    doc = await _seed(chat, title="Doc one")
    code = await _seed(chat, title="Util script", artifact_type="Code")
    response = await _get(chat, "/api/v1/artifacts?type=Code")
    ids = [item["id"] for item in response.json()["items"]]
    assert ids == [str(code)]
    assert str(doc) not in ids


async def test_list_artifacts_q_matches_title_case_insensitively() -> None:
    # ``q`` is a case-insensitive substring match on the (already-masked, I-6) title.
    chat = await _with_artifacts()
    await _seed(chat, title="Weekly review")
    hit = await _seed(chat, title="Outage summary")
    response = await _get(chat, "/api/v1/artifacts?q=OUTAGE")
    ids = [item["id"] for item in response.json()["items"]]
    assert ids == [str(hit)]


async def test_list_artifacts_sets_no_store() -> None:
    chat = await _with_artifacts()
    response = await _get(chat, "/api/v1/artifacts")
    assert response.headers.get("cache-control") == "no-store"


async def test_capabilities_does_not_read_a_body() -> None:
    # I-2: the route cannot be flipped by sending {"artifacts": true}.
    chat = await _with_artifacts(enabled=False)
    async with httpx.AsyncClient(transport=_app_for(chat), base_url="http://test") as client:
        response = await client.request(
            "GET",
            "/api/v1/capabilities",
            content=json.dumps({"artifacts": True}),
            headers={"Content-Type": "application/json"},
        )
    assert response.json()["artifacts"] is False
