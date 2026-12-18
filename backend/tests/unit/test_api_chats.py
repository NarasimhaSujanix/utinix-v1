"""Chats end to end on fakes: create, ask, reopen, list and delete; ownership by RLS semantics
(#123, #134; CH-17/18/19/35). Vault's fake follows the Postgres adapter's rules."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import yaml

from tests.unit.test_api_chat import ORG, QUESTION, answer, events, services
from utinix.api.app import create_app
from utinix.api.chats import title_from
from utinix.api.dev_identity import Principal
from utinix.api.wiring import ChatServices
from utinix.vault.fakes import FakeConversations

REPO = Path(__file__).resolve().parents[3]
REFUSAL = json.dumps({"verdict": {"kind": "refused", "reason": "not_found"}})


async def stored(*replies: str, store: FakeConversations | None = None) -> ChatServices:
    base = await services(*replies)
    store = store if store is not None else FakeConversations()
    return dataclasses.replace(base, chats=store, messages=store)


def as_user(base: ChatServices, user: str) -> ChatServices:
    return dataclasses.replace(base, principal=Principal(user, ORG, frozenset({"billing"})))


async def call(
    chat: ChatServices | None, method: str, path: str, body: object = None
) -> httpx.Response:
    transport = httpx.ASGITransport(app=create_app(chat))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        content = None if body is None else json.dumps(body)
        return await client.request(
            method, path, content=content, headers={"Content-Type": "application/json"}
        )


async def new_chat(chat: ChatServices, prompt: str = QUESTION) -> str:
    created = await call(chat, "POST", "/api/v1/chats", {"prompt": prompt, "tools": []})
    assert created.status_code == 201
    body: dict[str, Any] = created.json()
    assert body["title"]
    assert body["when"] == "today"
    assert body["starred"] is False
    return str(body["id"])


async def test_a_chat_is_created_answered_and_reopened_with_its_citations() -> None:
    chat = await stored("{}", answer())
    chat_id = await new_chat(chat)
    streamed = await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"text": QUESTION})
    assert streamed.status_code == 200
    citations = [e for e in events(streamed) if e["type"] == "citation"]
    assert citations
    assert all("chunk_id" not in e for e in citations)

    reopened = await call(chat, "GET", f"/api/v1/chats/{chat_id}")
    assert reopened.status_code == 200
    body = reopened.json()
    user, reply = body["messages"]
    assert (user["role"], user["text"]) == ("user", QUESTION)
    assert reply["role"] == "assistant"
    assert reply["outcome"] == "answered"
    assert reply["text"] == "Three times the assessed energy charge [1]."
    source = body["sources"][body["citations"]["1"]]
    assert body["citations"]["1"] == f"{reply['id']}#1"  # the key the SPA gives it live
    assert source["title"] == "Supply Code 2024"
    assert source["excerpt"] == citations[0]["quote"]

    listed = await call(chat, "GET", "/api/v1/chats?tab=active")
    assert [c["id"] for c in listed.json()["items"]] == [chat_id]
    assert (await call(chat, "GET", "/api/v1/chats?tab=archived")).json() == {"items": []}


async def test_a_refusal_is_stored_with_its_type() -> None:
    chat = await stored("{}", REFUSAL)
    chat_id = await new_chat(chat)
    await call(chat, "POST", f"/api/v1/chats/{chat_id}/messages", {"content": QUESTION})
    reply = (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).json()["messages"][-1]
    assert reply["outcome"] == "refused"
    assert reply.get("refusalType") in {"not_found", "out_of_scope"}


async def test_another_users_chat_is_not_found() -> None:
    alice = await stored("{}", answer())
    chat_id = await new_chat(alice)
    bob = as_user(alice, "user-2")
    for method, path, body in [
        ("GET", f"/api/v1/chats/{chat_id}", None),
        ("POST", f"/api/v1/chats/{chat_id}/messages", {"content": QUESTION}),
        ("DELETE", f"/api/v1/chats/{chat_id}", None),
    ]:
        response = await call(bob, method, path, body)
        assert response.status_code == 404, (method, path)
        assert response.json()["code"] == "chat_not_found"
    assert (await call(bob, "GET", "/api/v1/chats")).json() == {"items": []}
    assert (await call(alice, "GET", f"/api/v1/chats/{chat_id}")).status_code == 200


async def test_a_message_to_an_unknown_chat_is_refused_before_any_model_runs() -> None:
    chat = await stored()  # no scripted replies: a model call would fail the test
    response = await call(chat, "POST", f"/api/v1/chats/{uuid4()}/messages", {"content": "hi"})
    assert response.status_code == 404
    assert (await call(chat, "GET", "/api/v1/chats/not-a-uuid")).status_code == 404


async def test_a_deleted_chat_is_gone() -> None:
    chat = await stored()
    chat_id = await new_chat(chat)
    assert (await call(chat, "DELETE", f"/api/v1/chats/{chat_id}")).status_code == 204
    assert (await call(chat, "GET", f"/api/v1/chats/{chat_id}")).status_code == 404
    assert (await call(chat, "GET", "/api/v1/chats")).json() == {"items": []}


async def test_titles_are_masked_and_short() -> None:
    title = title_from("Why was my bill high? My phone is 9876543210 and " + "word " * 30)
    assert title is not None
    assert "9876543210" not in title.value
    assert len(title.value) <= 61
    assert title.value.endswith("…")
    assert title_from("   ") is None


async def test_without_storage_the_chat_routes_answer_503() -> None:
    chat = await services()
    for method, path in [("POST", "/api/v1/chats"), ("GET", "/api/v1/chats")]:
        response = await call(chat, method, path, {} if method == "POST" else None)
        assert response.status_code == 503
        assert response.json()["code"] == "chat_unavailable"


async def test_bodies_that_are_not_chats_are_rejected() -> None:
    chat = await stored()
    response = await call(chat, "POST", "/api/v1/chats", {"prompt": 7})
    assert response.status_code == 400


def test_the_chat_routes_are_in_the_contract() -> None:
    spec = yaml.safe_load((REPO / "contracts/openapi/chat.yaml").read_text(encoding="utf-8"))
    paths = spec["paths"]
    assert paths["/api/v1/chats"]["post"]["operationId"] == "createChat"
    assert paths["/api/v1/chats"]["get"]["operationId"] == "listChats"
    assert paths["/api/v1/chats/{id}"]["get"]["operationId"] == "getChat"
    assert "404" in paths["/api/v1/chats/{id}"]["get"]["responses"]
    assert "404" in paths["/api/v1/chats/{chat_id}/messages"]["post"]["responses"]
