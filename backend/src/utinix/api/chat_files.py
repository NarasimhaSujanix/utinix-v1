"""Files attached to a chat (CH-03/04/08), for the two file flows (``utinix_server.flows``).

A file is first uploaded (``POST /api/v1/uploads``: stored, in quarantine until scanned).
``POST /api/v1/chats/{chat_id}/attachments`` with its ``fileId`` then asks Lens to read it
into that chat; only with ``UTINIX_FILE_FLOW=lens``. With ``normal`` the file stays stored for
download and this route answers 409 ``file_reading_off``. Listing and removing work in both.

Only the uploader may attach their file, only to their own chat (I-2, I-5). The file's name,
size and type come from Vault's record of the upload, never from the request.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from utinix.api.auth import authenticate
from utinix.api.chat import problem
from utinix.api.dev_identity import Principal
from utinix.api.wiring import ChatServices
from utinix.vault.ports import (
    ATTACHMENT_MIME,
    MAX_ATTACHMENT_BYTES,
    MAX_CHAT_ATTACHMENT_BYTES,
    AttachmentKind,
    AttachmentRepository,
    NewAttachment,
    StoredAttachment,
)

_log = logging.getLogger("utinix.api")
router = APIRouter()
# The kinds Lens's Chat lane reads. JSON is a Vault attachment kind but Lens refuses it, so it
# is not offered here (Lens review of #575).
READ_KINDS: frozenset[AttachmentKind] = frozenset({"pdf", "docx", "txt"})
_KIND_OF: dict[str, AttachmentKind] = {
    mime: kind for kind, mime in ATTACHMENT_MIME.items() if kind in READ_KINDS
}


class AttachFile(BaseModel):
    """attachChatFile's body: an upload's id, and nothing a client could lie about."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    file_id: str = Field(alias="fileId", min_length=36, max_length=36)


def attachment_json(row: StoredAttachment) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "fileId": str(row.object_id),
        "name": row.filename.value,
        "kind": row.kind,
        "size": row.size_bytes,
        "status": row.status,
        "chunks": row.chunk_count,
        "error": row.error_code,
    }


async def _caller(
    request: Request,
) -> tuple[ChatServices, Principal, AttachmentRepository] | JSONResponse:
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    if services is None or services.attachments is None:
        return problem(503, "chat_files_unavailable", "Chat files are not set up on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    return services, principal, services.attachments


@router.post("/api/v1/chats/{chat_id}/attachments", operation_id="attachChatFile", status_code=201)
async def attach_chat_file(chat_id: str, request: Request) -> Response:  # noqa: PLR0911 - one answer per refusal
    bound = await _caller(request)
    if isinstance(bound, JSONResponse):
        return bound
    services, principal, attachments = bound
    if services.file_flow != "lens" or services.chat_files is None:
        return problem(409, "file_reading_off", "Files are kept but not read on this server")
    try:
        chat = UUID(chat_id)
        body = AttachFile.model_validate_json(await request.body())
        file_id = UUID(body.file_id)
    except (ValueError, ValidationError):
        return problem(400, "invalid_request", "The chat id or the file id is not valid")
    who = services.requester_for(principal)
    upload = await services.chat_files.uploaded_file(who, file_id)
    if upload is None:
        return problem(404, "file_not_found", "No such file")
    if upload.blocked:
        return problem(422, "file_blocked", "The virus scan refused this file")
    kind = _KIND_OF.get(upload.mime)
    if kind is None:
        return problem(415, "unsupported_type", "Only PDF, Word and text files are read")
    if upload.size_bytes > MAX_ATTACHMENT_BYTES:
        return problem(413, "file_too_large", "A chat file can be at most 20 MB")
    used = await attachments.chat_total_bytes(who, chat)
    if used + upload.size_bytes > MAX_CHAT_ATTACHMENT_BYTES:
        return problem(413, "chat_files_full", "A chat holds at most 50 MB of files")
    try:
        row = await attachments.create(
            who,
            NewAttachment(
                chat_id=chat,
                filename=upload.display_name,
                kind=kind,
                mime=upload.mime,
                size_bytes=upload.size_bytes,
                sha256=upload.sha256,
                object_id=upload.object_id,
            ),
        )
    except LookupError:
        return problem(404, "chat_not_found", "No such chat")
    _log.info("api.chat_file.attached", extra={"utinix.kind": kind})
    return JSONResponse(attachment_json(row), status_code=201)


@router.get("/api/v1/chats/{chat_id}/attachments", operation_id="listChatFiles")
async def list_chat_files(chat_id: str, request: Request) -> Response:
    bound = await _caller(request)
    if isinstance(bound, JSONResponse):
        return bound
    services, principal, attachments = bound
    try:
        chat = UUID(chat_id)
    except ValueError:
        return problem(400, "invalid_request", "The chat id is not valid")
    rows = await attachments.list_for_chat(services.requester_for(principal), chat)
    return JSONResponse({"items": [attachment_json(r) for r in rows], "flow": services.file_flow})


@router.delete(
    "/api/v1/chats/{chat_id}/attachments/{attachment_id}",
    operation_id="removeChatFile",
    status_code=204,
)
async def remove_chat_file(chat_id: str, attachment_id: str, request: Request) -> Response:
    bound = await _caller(request)
    if isinstance(bound, JSONResponse):
        return bound
    services, principal, attachments = bound
    try:
        chat, attachment = UUID(chat_id), UUID(attachment_id)
    except ValueError:
        return problem(400, "invalid_request", "The chat id or the file id is not valid")
    if not await attachments.delete(services.requester_for(principal), chat, attachment):
        return problem(404, "file_not_found", "No such file")
    return Response(status_code=204)
