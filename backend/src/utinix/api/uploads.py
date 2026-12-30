"""POST /api/v1/uploads: a file from the chat composer into Vault's object store (CH-04).

Contract: ``contracts/openapi/chat.yaml`` (uploadFile, ``FileRef``). The bytes go through Vault's
``ObjectStore`` port only, never straight to a bucket (ADR 0014): SeaweedFS when the server has
``UTINIX_S3_ENDPOINT``, otherwise the local folder. Every upload lands in quarantine as
``pending``; the scan worker (``utinix-scan-worker``) moves a clean file to ``ut-user-files`` and
keeps a blocked one in quarantine, so nothing is downloadable before ClamAV has seen it.

What is checked here, before anything is stored:
- a signed-in caller (Keystone session or the dev principal, I-2) and the CSRF token;
- size: at most ``MAX_UPLOAD_BYTES``, refused while reading, not after;
- type: from the bytes (Lens's signature sniff), the filename only as a tiebreak, and only the
  types Lens can read or OCR are accepted;
- the file name is masked by Shield before it is stored (I-6).

Nothing here logs a file name or content (I-1). The file is ``PER`` (one person's upload) with
no owner yet; attaching it to a message or project is CH-08 / PR-10.

With Utinix Files on (``UTINIX_FILES=1``) the upload is kept in the caller's own file space
instead, at the top level: the bytes are a ``user_space`` object owned by that person, so the
chat's Files list shows it and they can remove it there (trash, purged after 30 days). A name
already used there gets a number, as a desktop would: ``bill (2).pdf``.

Owner: Vault (Indra).
"""

from __future__ import annotations

import asyncio
import logging
import time
from email.parser import BytesParser
from email.policy import HTTP
from typing import Final
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from utinix.api.auth import authenticate
from utinix.api.chat import problem
from utinix.api.files import FileServices, caller_for
from utinix.api.wiring import ChatServices
from utinix.contracts.text import MaskedText
from utinix.keystone import Principal
from utinix.lens.api import detect_type, refine_container
from utinix.pulse import METRICS
from utinix.shield import api as shield
from utinix.vault.ports import FileExistsInFolderError, QuotaExceededError

router = APIRouter()
_log = logging.getLogger("utinix.api.uploads")

MAX_UPLOAD_BYTES: Final = 50 * 1024 * 1024  # one chat attachment; Vault's own cap is 200 MB
MAX_SAME_NAME: Final = 50  # "name (50).pdf" is the last number tried in the file space
_FORM_OVERHEAD: Final = 64 * 1024  # multipart boundaries and part headers
_NAME_MAX: Final = 255
# Media types Lens can read (or will OCR), with the short label the chat shows on the chip.
KINDS: Final[dict[str, str]] = {
    "application/pdf": "PDF",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PPTX",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "XLSX",
    "text/plain": "TXT",
    "text/markdown": "MD",
    "text/csv": "CSV",
    "application/json": "JSON",
    "image/png": "PNG",
    "image/jpeg": "JPG",
    "image/tiff": "TIFF",
}


class _TooLarge(Exception):
    pass


async def _body(request: Request) -> bytes:
    """The request body, refused as soon as it passes the limit (never buffered past it)."""
    limit = MAX_UPLOAD_BYTES + _FORM_OVERHEAD
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > limit:
        raise _TooLarge
    parts: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise _TooLarge
        parts.append(chunk)
    return b"".join(parts)


def _file_part(content_type: str, body: bytes) -> tuple[str, bytes] | None:
    """(filename, bytes) of the form field ``file``, parsed with the standard library; None
    when there is no such field or it is empty."""
    head = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1")
    message = BytesParser(policy=HTTP).parsebytes(head + body)
    if not message.is_multipart():
        return None
    for part in message.iter_parts():
        if part.get_param("name", header="content-disposition") != "file":
            continue
        data = part.get_payload(decode=True)
        if not isinstance(data, bytes) or not data:
            return None
        return part.get_filename() or "", data
    return None


def _masked_name(filename: str) -> MaskedText:
    """The display name: masked first (I-6), path parts dropped, cut to the column's limit."""
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = " ".join(shield.mask(base).value.split())[:_NAME_MAX]
    return MaskedText(name or "file")


def _space_name(name: MaskedText) -> MaskedText:
    """The display name as the file space takes it: no control characters, never "." or ".."."""
    value = "".join(c for c in name.value if ord(c) >= 0x20).strip()
    return MaskedText(value if value not in {"", ".", ".."} else "file")


def numbered(name: str, n: int) -> MaskedText:
    """The n-th file of the same name: "bill.pdf" -> "bill (2).pdf", kept within 255 characters.
    `name` is already masked."""
    stem, dot, ext = name.rpartition(".")
    if not stem or len(ext) > 16:  # ".env" or no real extension: number the whole name
        stem, dot, ext = name, "", ""
    suffix = f" ({n}){dot}{ext}"
    return MaskedText(stem[: _NAME_MAX - len(suffix)].rstrip() + suffix)


async def _keep_in_space(
    files: FileServices, principal: Principal, name: MaskedText, data: bytes, media_type: str
) -> tuple[UUID, MaskedText] | JSONResponse:
    """(stored object id, name used) for an upload kept at the top of the caller's file space."""
    space, who = files.space_for(principal.org_id), caller_for(principal)
    base = _space_name(name)
    for n in range(1, MAX_SAME_NAME + 1):
        tried = base if n == 1 else numbered(base.value, n)
        try:
            entry_id = await space.add_file(who, None, tried, data, media_type)
        except FileExistsInFolderError:
            continue
        except QuotaExceededError:
            return problem(413, "quota_exceeded", "Your file space is full; remove some files")
        entry = await space.get(who, entry_id)
        if entry is None or entry.object_id is None:  # pragma: no cover - just added by them
            return problem(503, "storage_unavailable", "The file store is not answering")
        return entry.object_id, entry.name
    return problem(409, "name_taken", "Too many files with this name; rename it first")


async def _read_upload(request: Request) -> tuple[str, bytes, str] | JSONResponse:
    """(filename, bytes, media type) from the form, or the problem that refuses it."""
    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("multipart/form-data"):
        return problem(415, "unsupported_media_type", "Send the file as multipart/form-data")
    try:
        body = await _body(request)
    except _TooLarge:
        return problem(413, "file_too_large", "A file can be at most 50 MB")
    found = await asyncio.to_thread(_file_part, content_type, body)
    if found is None:
        return problem(400, "invalid_request", "The form has no file, or the file is empty")
    filename, data = found
    if len(data) > MAX_UPLOAD_BYTES:
        return problem(413, "file_too_large", "A file can be at most 50 MB")
    detected = await asyncio.to_thread(refine_container, data, detect_type(data[:8192], filename))
    if detected.media_type not in KINDS:
        return problem(415, "unsupported_type", "This type of file cannot be read")
    return filename, data, detected.media_type


async def _store(
    request: Request, principal: Principal, name: MaskedText, data: bytes, media_type: str
) -> tuple[UUID, MaskedText] | JSONResponse:
    """(object id, name kept) in the caller's file space when Utinix Files is on, otherwise in
    the chat's object store as before."""
    files: FileServices | None = getattr(request.app.state, "files", None)
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    started = time.perf_counter()
    try:
        if files is not None:
            kept = await _keep_in_space(files, principal, name, data, media_type)
            store = files.store
        elif services is not None and services.objects is not None:
            object_id = await services.objects(principal.org_id).put(
                data,
                mime=media_type,
                privacy_class="PER",
                display_name=name,
                created_by=services.requester_for(principal).user_id,
            )
            kept, store = (object_id, name), services.object_store
        else:  # pragma: no cover - upload_file refuses this first
            return problem(503, "uploads_unavailable", "Files are not stored on this server")
    except ConnectionError:
        _log.warning("api.upload.store_unavailable")
        return problem(503, "storage_unavailable", "The file store is not answering")
    if not isinstance(kept, JSONResponse):
        METRICS.store_op(store, "put", time.perf_counter() - started)
    return kept


@router.post("/api/v1/uploads", operation_id="uploadFile", status_code=201)
async def upload_file(request: Request) -> Response:
    services: ChatServices | None = getattr(request.app.state, "chat", None)
    files: FileServices | None = getattr(request.app.state, "files", None)
    if files is None and (services is None or services.objects is None):
        return problem(503, "uploads_unavailable", "Files are not stored on this server")
    principal = await authenticate(request)  # Keystone's session, or the dev principal (I-2)
    if isinstance(principal, JSONResponse):
        return principal
    upload = await _read_upload(request)
    if isinstance(upload, JSONResponse):
        return upload
    filename, data, media_type = upload
    kind = KINDS[media_type]
    stored = await _store(request, principal, _masked_name(filename), data, media_type)
    if isinstance(stored, JSONResponse):
        return stored
    file_id, name = stored
    _log.info("api.upload.stored", extra={"utinix.kind": kind, "utinix.bytes": len(data)})
    return JSONResponse(
        {"fileId": str(file_id), "name": name.value, "size": len(data), "kind": kind},
        status_code=201,
    )
