"""The caller's chats: create, list, get and delete (#123, #134; CH-17/18/19/35).

Contract: ``contracts/openapi/chat.yaml`` (createChat, listChats, getChat, deleteChat). The
server picks a chat's id; every later call names it. Ownership is enforced by Vault's row-level
security on the session user (I-2, I-5): another user's chat looks exactly like no chat, so it
answers 404. Titles are masked by Shield before they are stored (I-6). Nothing here logs text
(I-1). Archive, rename and star are #161 and #162; tab=archived lists nothing until then.

Contract first drafted by Madhan in PR #142.

Owner: Weave (Madhan).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from utinix.api.auth import authenticate
from utinix.api.chat import problem
from utinix.api.dev_identity import Principal
from utinix.api.wiring import ChatServices
from utinix.contracts.text import MaskedText
from utinix.shield import api as shield
from utinix.vault.ports import ChatRepository, ChatSummary, MessageRepository, StoredMessage

router = APIRouter()

_LOCAL = ZoneInfo("Asia/Kolkata")  # "today" and "yesterday" are the utility's days
_TITLE_CHARS = 60
_UNTITLED = "New chat"
# Vault's refusal reasons, as the SSE ``refusal_type`` names them (see chat.py's storing).
_REFUSAL_TYPES = {
    "not_found": "not_found",
    "no_permission": "not_permitted",
    "out_of_scope": "out_of_scope",
}


class NewChat(BaseModel):
    """createChat's body. Only ``prompt`` and ``title`` are honoured in P0."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    prompt: str | None = Field(default=None, max_length=4000)
    title: str | None = Field(default=None, max_length=200)
    assistant_id: str | None = Field(default=None, max_length=64, alias="assistantId")
    project_id: str | None = Field(default=None, max_length=64, alias="projectId")
    tools: Sequence[str] = Field(default=(), max_length=32)
    attachments: Sequence[str] = Field(default=(), max_length=32)


@dataclass(frozen=True, slots=True)
class _Bound:
    services: ChatServices
    principal: Principal
    chats: ChatRepository
    messages: MessageRepository


async def _bind(request: Request) -> _Bound | JSONResponse:
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None or services.chats is None or services.messages is None:
        return problem(503, "chat_unavailable", "Chats are not stored on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    return _Bound(services, principal, services.chats, services.messages)


def title_from(text: str) -> MaskedText | None:
    """A short title from the first question: masked first (I-6), then cut at a word."""
    words = " ".join(shield.mask(text).value.split())
    if not words:
        return None
    if len(words) > _TITLE_CHARS:
        cut = words[:_TITLE_CHARS].rsplit(" ", 1)[0] or words[:_TITLE_CHARS]
        words = cut.rstrip(" ,.;:") + "…"
    return MaskedText(words)


def _when(updated: datetime, now: datetime) -> str:
    days = (now.astimezone(_LOCAL).date() - updated.astimezone(_LOCAL).date()).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    return "thisWeek" if days < 7 else "older"  # within a week


def summary_json(chat: ChatSummary, now: datetime) -> dict[str, Any]:
    """``#/components/schemas/ChatSummary``."""
    return {
        "id": str(chat.id),
        "title": chat.title.value if chat.title is not None else _UNTITLED,
        "starred": chat.pinned,
        "projectId": None,
        "when": _when(chat.updated_at, now),
        "updatedAt": chat.updated_at.isoformat(),
    }


def _message_json(message: StoredMessage) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(message.ref.id),
        "role": message.role,
        "createdAt": message.ref.created_at.isoformat(),
    }
    if message.text is not None:
        out["text"] = message.text.value
    if message.role == "assistant":
        out["outcome"] = "answered" if message.status == "answered" else "refused"
        refusal = _REFUSAL_TYPES.get(message.refusal_reason or "")
        if refusal is not None:
            out["refusalType"] = refusal
    return out


def chat_json(
    chat: ChatSummary, history: Sequence[StoredMessage], titles: Mapping[UUID, str], now: datetime
) -> dict[str, Any]:
    """``#/components/schemas/Chat``: the summary, the messages, and their citations.

    Source ids are ``<message id>#<ref>``, the key the chat SPA gives a live citation, so each
    answer's [1] opens its own quote. ``citations`` maps a number to a source id; a later
    answer's [1] replaces an earlier one's there (kept for older clients).
    """
    citations: dict[str, str] = {}
    sources: dict[str, dict[str, Any]] = {}
    for message in history:
        for ref, cite in enumerate(message.citations, start=1):
            source_id = f"{message.ref.id}#{ref}"
            citations[str(ref)] = source_id
            sources[source_id] = {
                "id": source_id,
                "title": titles.get(cite.document_version_id, "Source"),
                "kind": "knowledge-article",
                "via": str(cite.clause_id or cite.chunk_id),
                "excerpt": cite.quote,
                "accessOk": True,
                "retrievedAt": message.ref.created_at.isoformat(),
            }
    return {
        **summary_json(chat, now),
        "messages": [_message_json(m) for m in history],
        "citations": citations,
        "sources": sources,
    }


@router.post("/api/v1/chats", operation_id="createChat", status_code=201)
async def create_chat(request: Request) -> Response:
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    try:
        body = NewChat.model_validate_json(await request.body() or b"{}")
    except ValidationError:
        return problem(400, "invalid_request", "The chat is not valid")
    title = title_from(body.title or body.prompt or "")
    who = bound.services.requester_for(bound.principal)
    chat_id = await bound.chats.create(who, title)
    created = await bound.chats.get(who, chat_id)
    if created is None:  # RLS hid a row this transaction wrote: a wiring bug, fail closed
        return problem(503, "chat_unavailable", "The chat could not be stored")
    return JSONResponse(summary_json(created, bound.services.clock.now()), status_code=201)


@router.get("/api/v1/chats", operation_id="listChats")
async def list_chats(request: Request) -> Response:
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    query = request.query_params
    try:
        limit = max(1, min(int(query.get("limit", "50")), 200))
    except ValueError:
        return problem(400, "invalid_request", "limit must be a number")
    if query.get("tab") == "archived":  # archiving is #162
        return JSONResponse({"items": []})
    chats = await bound.chats.recent(bound.services.requester_for(bound.principal), limit)
    if query.get("starred") == "true":
        chats = [c for c in chats if c.pinned]
    needle = query.get("q", "").strip().casefold()
    if needle:
        chats = [c for c in chats if c.title is not None and needle in c.title.value.casefold()]
    now = bound.services.clock.now()
    return JSONResponse({"items": [summary_json(c, now) for c in chats]})


def _chat_id(raw: str) -> UUID | None:
    try:
        return UUID(raw)
    except ValueError:
        return None


@router.get("/api/v1/chats/{chat_id}", operation_id="getChat")
async def get_chat(chat_id: str, request: Request) -> Response:
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    who = bound.services.requester_for(bound.principal)
    wanted = _chat_id(chat_id)
    chat = await bound.chats.get(who, wanted) if wanted is not None else None
    if chat is None or wanted is None:
        return problem(404, "chat_not_found", "No such chat")
    history = await bound.messages.history(who, wanted)
    versions = {c.document_version_id for m in history for c in m.citations}
    titles: dict[UUID, str] = {}
    if versions:
        described = await bound.services.sources.describe(versions)
        titles = {version: source.title for version, source in described.items()}
    return JSONResponse(chat_json(chat, history, titles, bound.services.clock.now()))


@router.delete("/api/v1/chats/{chat_id}", operation_id="deleteChat")
async def delete_chat(chat_id: str, request: Request) -> Response:
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    wanted = _chat_id(chat_id)
    who = bound.services.requester_for(bound.principal)
    if wanted is None or not await bound.chats.delete(who, wanted):
        return problem(404, "chat_not_found", "No such chat")
    return Response(status_code=204)
