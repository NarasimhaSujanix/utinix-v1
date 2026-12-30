"""The caller's chats: create, list, get and delete (#123, #134; CH-17/18/19/35).

Contract: ``contracts/openapi/chat.yaml`` (createChat, listChats, getChat, deleteChat). The
server picks a chat's id; every later call names it. Ownership is enforced by Vault's row-level
security on the session user (I-2, I-5): another user's chat looks exactly like no chat, so it
answers 404. Titles are masked by Shield before they are stored (I-6). Nothing here logs text
(I-1). Rename and star are #161; archive is #162 and tab=archived lists nothing until then.

Contract first drafted by Madhan in PR #142.

Owner: Weave (Madhan).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from utinix.api.auth import authenticate
from utinix.api.chat import problem
from utinix.api.dev_identity import Principal
from utinix.api.wiring import UPLOAD_TITLE, ChatServices
from utinix.contracts.text import MaskedText
from utinix.shield import api as shield
from utinix.vault.ports import (
    ChatRepository,
    ChatSummary,
    MessageRepository,
    Requester,
    ShareRepository,
    ShareView,
    StoredMessage,
)
from utinix.weave.internal.blocks import stored_blocks

router = APIRouter()

_LOCAL = ZoneInfo("Asia/Kolkata")  # "today" and "yesterday" are the utility's days
_TITLE_CHARS = 60
_RENAME_CHARS = 200  # conversation.chat's title CHECK; a rename may use the full column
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


class ChatPatchBody(BaseModel):
    """patchChat's body (#161): `title` and `starred`, at least one required.

    `projectId` and `keepActive` are rejected until the Projects layer lands (#166), so the
    SPA gets a typed 400 instead of a field that is silently ignored.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    title: str | None = Field(default=None, min_length=1, max_length=200)
    starred: bool | None = None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> Self:
        if self.title is None and self.starred is None:
            msg = "at least one of title or starred is required"
            raise ValueError(msg)
        return self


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


# Ingress masking leaves "[NAME]" (or "[NAME_1]") where a person was named, and there is no
# unmask path (I-6). A title never shows the placeholder: "I am [NAME]" goes, and any other
# name reads "…" ("Can Mr … in my team take earned leave").
_INTRO_PLACEHOLDER = re.compile(
    r"(?i)[,\s]*\b(?:i am|i'm|this is|my name is|myself)\s+\[(?:NAME|ADDRESS|EMAIL)(?:_\d+)?\]"
)
_ANY_PLACEHOLDER = re.compile(r"\[(?:NAME|ADDRESS|EMAIL)(?:_\d+)?\]")


def shown_title(title: str) -> str:
    """``title`` as the chat list shows it: no masked-detail placeholder."""
    title = _ANY_PLACEHOLDER.sub("…", _INTRO_PLACEHOLDER.sub("", title))
    return " ".join(title.split()).strip(" ,") or _UNTITLED


def title_from(text: str) -> MaskedText | None:
    """A short title from the first question: masked first (I-6), then cut at a word.

    None ("New chat") when Shield's abuse list matches, so an insult is never the chat's name
    in the sidebar (#534). The message itself is still answered and stored as typed.
    """
    if shield.has_abusive_words(text):
        return None
    masked = " ".join(shield.mask(text).value.split())
    words = shown_title(masked) if masked else ""
    if words == _UNTITLED:
        words = ""
    if not words:
        return None
    if len(words) > _TITLE_CHARS:
        cut = words[:_TITLE_CHARS].rsplit(" ", 1)[0] or words[:_TITLE_CHARS]
        words = cut.rstrip(" ,.;:") + "…"
    return MaskedText(words)


def rename_title(text: str) -> MaskedText | None:
    """A user's new title (#161): masked first (I-6), then cut at a word inside Vault's column.

    ``None`` when nothing survives masking; the route then rejects the patch.
    """
    words = " ".join(shield.mask(text).value.split())
    if not words:
        return None
    if len(words) > _RENAME_CHARS:
        cut = words[:_RENAME_CHARS].rsplit(" ", 1)[0] or words[:_RENAME_CHARS]
        words = cut.rstrip(" ,.;:")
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
        "title": shown_title(chat.title.value) if chat.title is not None else _UNTITLED,
        "starred": chat.pinned,
        "projectId": None,
        "when": _when(chat.updated_at, now),
        "updatedAt": chat.updated_at.isoformat(),
    }


def _message_json(message: StoredMessage, *, rich: bool = False) -> dict[str, Any]:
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
        if rich and message.status == "answered" and message.text is not None:
            # ADR 0026: the stored text is the answer's blocks as markdown; read back, the
            # reopened chat shows the blocks the live answer showed (follow-ups are not kept).
            blocks = stored_blocks(message.text.value, len(message.citations))
            if blocks:
                out["blocks"] = blocks
    return out


def chat_json(  # noqa: PLR0913 - keyword-only past the first four
    chat: ChatSummary,
    history: Sequence[StoredMessage],
    titles: Mapping[UUID, str],
    now: datetime,
    *,
    rich: bool = False,
    user_files: frozenset[UUID] = frozenset(),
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
                # A quote from a file the user attached is shown as theirs (ADR 0035).
                "kind": (
                    "pdf-attached"
                    if cite.document_version_id in user_files
                    else "knowledge-article"
                ),
                "via": str(cite.clause_id or cite.chunk_id),
                "excerpt": cite.quote,
                "accessOk": True,
                "retrievedAt": message.ref.created_at.isoformat(),
            }
    return {
        **summary_json(chat, now),
        "messages": [_message_json(m, rich=rich) for m in history],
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


_FILENAME_SAFE = re.compile(r"[^A-Za-z0-9._ \-]+")
_EXPORT_MAX_MESSAGES = 200  # matches ``MessageRepository.history``'s default


def _export_filename(chat: ChatSummary) -> str:
    """ASCII filename for Content-Disposition, from the chat's masked title (#164).

    Anything that is not a letter, digit, dot, underscore, space or hyphen is replaced with
    ``-``; the result is trimmed and capped. Titles are already masked (I-6), so no
    unredacted PII can leak into the filename.
    """
    title = shown_title(chat.title.value) if chat.title is not None else _UNTITLED
    safe = _FILENAME_SAFE.sub("-", title).strip(" -") or "chat"
    return f"{safe[:80]}.md"


def chat_to_markdown(
    chat: ChatSummary, history: Sequence[StoredMessage], titles: Mapping[UUID, str]
) -> str:
    """Render one chat as a markdown transcript, citations as footnotes (#164).

    - Title as H1.
    - Each turn as ``## You`` / ``## Utinix`` followed by the masked text (I-6).
    - Each assistant citation becomes a ``[^n]`` footnote, keyed by ``<message id>#<ref>`` so
      two messages that both cite ``[1]`` do not collide. The footnote body carries the
      source title and the exact quoted span.
    - A refusal reports its type on the assistant line instead of a body.

    Pure; no I/O. The route calls this on history already loaded through RLS.
    """
    title = shown_title(chat.title.value) if chat.title is not None else _UNTITLED
    out: list[str] = [f"# {title}", ""]
    footnotes: list[tuple[str, str]] = []  # (key, body), in order of first appearance
    for message in history:
        heading = "## You" if message.role == "user" else "## Utinix"
        out.append(heading)
        out.append("")
        if message.role == "assistant" and message.status != "answered":
            refusal = _REFUSAL_TYPES.get(message.refusal_reason or "", "refused")
            out.append(f"_(no answer — {refusal})_")
            out.append("")
            continue
        body = message.text.value if message.text is not None else ""
        # Replace each ``[n]`` marker with the chat-wide footnote key, so the markdown
        # renderer shows the right source under the right message.
        cite_keys = {
            ref: f"{message.ref.id}-{ref}" for ref, _ in enumerate(message.citations, start=1)
        }
        if cite_keys:
            body = re.sub(
                r"\[(\d+)\]",
                lambda m, keys=cite_keys: f"[^{keys.get(int(m.group(1)), m.group(1))}]",
                body,
            )
        out.append(body)
        out.append("")
        for ref, cite in enumerate(message.citations, start=1):
            key = cite_keys[ref]
            source = titles.get(cite.document_version_id, "Source")
            footnotes.append((key, f'{source} — "{cite.quote}"'))
    if footnotes:
        out.append("")
        for key, body in footnotes:
            out.append(f"[^{key}]: {body}")
    return "\n".join(out).rstrip() + "\n"


@router.get("/api/v1/chats/{chat_id}:export", operation_id="exportChatMarkdown")
async def export_chat_markdown(chat_id: str, request: Request) -> Response:
    """Export one chat as a markdown transcript (#164).

    Owner-only: Vault's RLS treats another user's id as missing, so cross-user → 404 like
    every other chat read. The response is ``text/markdown; charset=utf-8`` with a
    Content-Disposition filename derived from the masked chat title.
    """
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    wanted = _chat_id(chat_id)
    who = bound.services.requester_for(bound.principal)
    chat = await bound.chats.get(who, wanted) if wanted is not None else None
    if chat is None or wanted is None:
        return problem(404, "chat_not_found", "No such chat")
    history = await bound.messages.history(who, wanted, limit=_EXPORT_MAX_MESSAGES)
    titles, _ = await _cited_titles(bound, who, wanted, history)
    body = chat_to_markdown(chat, history, titles)
    return PlainTextResponse(
        body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{_export_filename(chat)}"'},
    )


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
    titles, user_files = await _cited_titles(bound, who, wanted, history)
    now = bound.services.clock.now()
    rich = bound.services.answer_format == "blocks"
    return JSONResponse(chat_json(chat, history, titles, now, rich=rich, user_files=user_files))


async def _cited_titles(
    bound: _Bound, who: Requester, chat_id: UUID, history: Sequence[StoredMessage]
) -> tuple[dict[UUID, str], frozenset[UUID]]:
    """The title of every source the chat's answers cite, and which of them are the user's files.

    The utility's documents come from Lens's source lookup. A quote from a file the user attached
    to this chat (the Lens file flow, ADR 0035) is titled ``UPLOAD_TITLE`` + its masked name, so
    a reopened answer still shows it as their own file, never as one of the utility's documents.
    """
    versions = {c.document_version_id for m in history for c in m.citations}
    if not versions:
        return {}, frozenset()
    described = await bound.services.sources.describe(versions)
    titles = {version: source.title for version, source in described.items()}
    attachments = bound.services.attachments
    missing = versions - titles.keys()
    if not missing or attachments is None:
        return titles, frozenset()
    files = {
        row.id: row.filename.value
        for row in await attachments.list_for_chat(who, chat_id)
        if row.id in missing
    }
    titles.update({file_id: UPLOAD_TITLE + name for file_id, name in files.items()})
    return titles, frozenset(files)


# ---- share-chat tokens (I-10, ADR 0025, #163) ---------------------------------
# Declared BEFORE ``delete_chat`` on purpose: ``DELETE /chats/{id}`` and
# ``DELETE /chats/{id}:share`` both match ``/chats/abc:share`` in Starlette
# (``{chat_id}`` would capture ``abc:share``), so the more specific route must
# win by registration order. One mint, one revoke-all, one public redeem.
# Identity comes from the verified session (I-2); the public redeem is
# unauthenticated because the token *is* the authority. All three answer 503
# if the server was built without a ``ShareRepository`` (the retrieval-only CLI path).


class ShareBody(BaseModel):
    """shareChat's body. ``expiresAt`` is the only field the P0 backend consumes;
    the scaffold fields ``scope``/``invitees``/``permission`` are accepted and
    ignored until #155's wider ruling lands."""

    model_config = ConfigDict(extra="ignore", strict=False)

    expiresAt: datetime | None = Field(default=None)


def _shares(request: Request) -> ShareRepository | None:
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    return services.shares if services is not None else None


def _share_url(request: Request, token: str) -> str:
    """Reader-facing redemption URL. Uses the request's own origin so a proxy that
    serves the chat SPA under a sub-path sees a URL that still works when pasted."""
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/v1/s/{token}"


@router.post("/api/v1/chats/{chat_id}:share", operation_id="shareChat")
async def share_chat(chat_id: str, request: Request) -> Response:
    """Mint one share-link for a chat the caller owns (I-10, ADR 0025).

    Returns the plain token exactly once, inside a URL; the server keeps only its
    sha256 hash. A non-owner's chat answers 404 — the same shape RLS gives to any
    other unknown chat.
    """
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    shares = _shares(request)
    if shares is None:
        return problem(503, "share_unavailable", "Share-link storage is not wired on this server")
    wanted = _chat_id(chat_id)
    if wanted is None:
        return problem(404, "chat_not_found", "No such chat")
    try:
        raw = await request.body()
        body = ShareBody.model_validate_json(raw) if raw else ShareBody()
    except ValidationError as err:
        return problem(422, "invalid_body", str(err))
    who = bound.services.requester_for(bound.principal)
    try:
        token = await shares.create(who, wanted, expires_at=body.expiresAt)
    except LookupError:
        return problem(404, "chat_not_found", "No such chat")
    return JSONResponse({"url": _share_url(request, token)})


@router.delete("/api/v1/chats/{chat_id}:share", operation_id="revokeChatShares")
async def revoke_chat_shares(chat_id: str, request: Request) -> Response:
    """Revoke every live share-link on a chat the caller owns (idempotent)."""
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    shares = _shares(request)
    if shares is None:
        return problem(503, "share_unavailable", "Share-link storage is not wired on this server")
    wanted = _chat_id(chat_id)
    if wanted is None:
        return Response(status_code=204)  # unknown id: same shape as "no live shares"
    who = bound.services.requester_for(bound.principal)
    await shares.revoke(who, wanted)
    return Response(status_code=204)


def _shared_message_json(message: StoredMessage) -> dict[str, Any]:
    """Masked, admin-field-free view served to a share-token holder. No ``status``,
    no ``refusal_reason``, no owner identifiers (ADR 0025)."""
    return {
        "id": str(message.ref.id),
        "role": message.role,
        "text": str(message.text) if message.text is not None else "",
        "citations": [{"quote": c.quote} for c in message.citations],
    }


@router.get("/api/v1/s/{token}", operation_id="redeemSharedChat")
async def redeem_shared_chat(token: str, request: Request) -> Response:
    """Unauthenticated read of a chat via a share token (I-10, ADR 0025).

    Unknown, revoked, and expired tokens all answer 404 so a scanner cannot tell a
    live chat id from a dead one.
    """
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None or services.shares is None or services.messages is None:
        return problem(503, "share_unavailable", "Share-link storage is not wired on this server")
    view: ShareView | None = await services.shares.resolve(token)
    if view is None:
        return problem(404, "share_not_found", "No such share")
    # The redeemer inherits the owner's retrieval scope for history read: Vault's RLS
    # scopes the rows for the owner's org, and the admin-field-free projection ensures
    # the reader sees only masked text and verified quotes (I-1, I-6).
    owner = Requester(org_id=view.owner_org_id, user_id=view.created_by)
    history = await services.messages.history(owner, view.chat_id)
    return JSONResponse(
        {
            "createdAt": view.created_at.isoformat(),
            "expiresAt": None,  # resolve() filters expired already
            "messages": [_shared_message_json(m) for m in history],
        }
    )


async def _apply_patch(
    bound: _Bound, who: Requester, chat_id: UUID, body: ChatPatchBody
) -> JSONResponse | None:
    """Apply the honoured fields (#161); the problem response when the patch cannot be applied."""
    if body.title is not None:
        title = rename_title(body.title)
        if title is None:
            return problem(400, "invalid_request", "The new title is empty")
        if not await bound.chats.rename(who, chat_id, title):
            return problem(404, "chat_not_found", "No such chat")
    if body.starred is not None and not await bound.chats.pin(who, chat_id, body.starred):
        return problem(404, "chat_not_found", "No such chat")
    return None


@router.patch("/api/v1/chats/{chat_id}", operation_id="patchChat")
async def patch_chat(chat_id: str, request: Request) -> Response:
    """Rename and/or star the caller's chat (#161). Another user's chat answers 404 (RLS)."""
    bound = await _bind(request)
    if isinstance(bound, JSONResponse):
        return bound
    try:
        body = ChatPatchBody.model_validate_json(await request.body() or b"{}")
    except ValidationError:
        return problem(400, "invalid_request", "The chat patch is not valid")
    wanted = _chat_id(chat_id)
    if wanted is None:
        return problem(404, "chat_not_found", "No such chat")
    who = bound.services.requester_for(bound.principal)
    failed = await _apply_patch(bound, who, wanted, body)
    if failed is not None:
        return failed
    chat = await bound.chats.get(who, wanted)
    if chat is None:  # RLS hid a row this transaction wrote: a wiring bug, fail closed
        return problem(503, "chat_unavailable", "The chat could not be stored")
    return JSONResponse(summary_json(chat, bound.services.clock.now()))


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
