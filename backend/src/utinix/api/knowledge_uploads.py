"""POST /admin/v1/uploads: one knowledge document from the console into Vault's object store.

Contract: ``contracts/openapi/admin.yaml`` (uploadKnowledgeFile). The answer's `object_ref` is
what POST /admin/v1/ingestions takes, so publishing a file is two calls: store it here, then
say which collection it belongs to and when it is in force. The file is not readable by
anyone until Vault's scan worker clears it; the ingestion job waits for that.

Checked before anything is stored (OWASP File Upload Cheat Sheet), in this order:

- the caller: signed in, a knowledge owner or platform admin, with the CSRF token (I-2);
- the size, while reading: the Knowledge lane sets no limit of its own, so the bound is what
  one Vault object can hold (`MAX_KNOWLEDGE_BYTES`);
- the file: Lens's intake gate, the same one the worker runs, so a file it would refuse is
  refused here, where someone is waiting for the answer, with the same typed reason. It never
  parses; the parsers run only in the worker's sandbox.

Nothing here logs a file name or content (I-1), and the name kept for display is masked (I-6).

Owner: Lens (Narasimha).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from email.message import Message
from email.parser import BytesHeaderParser
from email.policy import HTTP
from typing import Final
from uuid import UUID, uuid5

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from utinix.api.auth import authenticate, forbidden
from utinix.api.ingestion import WRITERS
from utinix.api.problems import problem_response
from utinix.contracts.text import MaskedText
from utinix.keystone import Principal
from utinix.lens.api import KNOWLEDGE, FailureReason, IngestionError, admit
from utinix.shield import api as shield
from utinix.vault.ports import ObjectStore

_log = logging.getLogger("utinix.api.knowledge_uploads")

MAX_KNOWLEDGE_BYTES: Final = 200 * 1024 * 1024
"""Vault's cap for one object. Not a Lens limit: the Knowledge lane has none for now."""
_FORM_OVERHEAD: Final = 64 * 1024  # boundaries and part headers
_NAME_MAX: Final = 255
# `safety-policy@1.pdf`: a version number, which no e-mail domain is, then the file type.
_VERSIONED: Final = re.compile(r"(.*@\d{1,4}(?:\.\d{1,4})*)(\.[A-Za-z]{2,5})", re.DOTALL)
_PART_HEADERS_MAX: Final = 16 * 1024
_REASON_BYTES_MAX: Final = 16 * 1024
_READ_SECONDS: Final = 900.0  # 200 MB at about 2 Mbit/s
_AT_ONCE: Final = 2  # bodies are held in memory: two of the largest are 400 MB

# A refusal about the size or the type has an HTTP status of its own; any other is a 422.
_STATUS: Final = {
    FailureReason.TOO_LARGE: status.HTTP_413_CONTENT_TOO_LARGE,
    FailureReason.TYPE_NOT_ALLOWED: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    FailureReason.UNSUPPORTED_TYPE: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    FailureReason.TYPE_MISMATCH: status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
}

StoresFor = Callable[[Principal], ObjectStore]


class KnowledgeUpload(BaseModel):
    """A stored file. `object_ref` goes into the ingestion request."""

    model_config = ConfigDict(extra="forbid")

    object_ref: str
    name: str
    media_type: str
    size_bytes: int


class _TooLarge(Exception):
    """The body passed the limit."""


async def _body(request: Request) -> bytearray:
    """The request body, refused as soon as it passes the limit, never held past it."""
    limit = MAX_KNOWLEDGE_BYTES + _FORM_OVERHEAD
    declared = request.headers.get("content-length", "")
    if declared.isascii() and declared.isdigit() and int(declared[:20]) > limit:
        raise _TooLarge
    body = bytearray()
    async for piece in request.stream():
        if len(body) + len(piece) > limit:
            raise _TooLarge
        body += piece
    return body


def _boundary(content_type: str) -> bytes | None:
    header = Message()
    header["Content-Type"] = content_type
    if header.get_content_type() != "multipart/form-data":
        return None
    boundary = header.get_param("boundary")
    if not isinstance(boundary, str) or not 1 <= len(boundary) <= 70 or not boundary.isascii():
        return None  # RFC 2046: 1 to 70 ASCII characters
    return boundary.encode("ascii")


def form_file(body: bytes | bytearray, boundary: bytes) -> tuple[str, bytes] | None:
    """(filename, content) of a form that holds one part, the file field ``file``; else None.

    The standard library's parser decodes the whole message to text and splits it into lines,
    several times the memory of a large file, so only the part's headers go to it. A form with
    any other part is refused, not searched: two readers must never disagree on which file it
    was.
    """
    opening, closing = b"--" + boundary + b"\r\n", b"\r\n--" + boundary
    if not body.startswith(opening):
        return None
    headers_end = body.find(b"\r\n\r\n", len(opening), len(opening) + _PART_HEADERS_MAX)
    if headers_end < 0:
        return None
    start = headers_end + 4
    end = body.find(closing, start)
    if end < 0 or body[end + len(closing) :].strip() != b"--":
        return None
    headers = BytesHeaderParser(policy=HTTP).parsebytes(bytes(body[len(opening) : start]))
    is_the_file = (
        headers.get_content_disposition() == "form-data"
        and headers.get_param("name", header="content-disposition") == "file"
        # RFC 7578 retired it, and decoding would change what was checked
        and headers.get("content-transfer-encoding") is None
    )
    if not is_the_file:
        return None
    return headers.get_filename() or "", bytes(body[start:end])


def take_reason(body: bytearray, boundary: bytes) -> str | None:
    """Take a leading text field `reason` off the form and return it; None when it has none.

    What is left is again a form of one part, the file, for `form_file` to judge. Only a first
    part of that name is taken, so a form still cannot hide a second file."""
    opening, closing = b"--" + boundary + b"\r\n", b"\r\n--" + boundary
    if not body.startswith(opening):
        return None
    headers_end = body.find(b"\r\n\r\n", len(opening), len(opening) + _PART_HEADERS_MAX)
    end = body.find(closing, headers_end + 4, headers_end + 4 + _REASON_BYTES_MAX)
    if headers_end < 0 or end < 0:
        return None
    headers = BytesHeaderParser(policy=HTTP).parsebytes(bytes(body[len(opening) : headers_end + 4]))
    if (
        headers.get_content_disposition() != "form-data"
        or headers.get_param("name", header="content-disposition") != "reason"
        or headers.get_filename() is not None
    ):
        return None
    reason = bytes(body[headers_end + 4 : end]).decode("utf-8", errors="replace")
    del body[: end + 2]  # up to the next part's own boundary line
    return reason


def masked_name(filename: str) -> MaskedText:
    """The name shown to staff: masked first (I-6), then cut to the column's length."""
    # With the file type on it, Shield would read a name ending in a version as an e-mail address.
    versioned = _VERSIONED.fullmatch(filename)
    stem, file_type = versioned.groups() if versioned else (filename, "")
    name = " ".join((shield.mask(stem).value + file_type).split())[:_NAME_MAX]
    return MaskedText(name or "file")


def _staff_id(who: Principal) -> UUID:
    """The staff record's id. The dev principal names its user by a string, so it gets a UUID
    derived from its organisation and name, as in `wiring.ChatServices.requester_for`."""
    try:
        return UUID(who.user_id)
    except ValueError:
        return uuid5(who.org_id, who.user_id)


def _refused(error: IngestionError) -> JSONResponse:
    return problem_response(
        status_code=_STATUS.get(error.reason, status.HTTP_422_UNPROCESSABLE_CONTENT),
        title="File not accepted",
        code=error.reason.value,
        detail=f"The file was refused before it was stored ({error.detail_code}).",
    )


def _bad_form() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_400_BAD_REQUEST,
        title="No file in the form",
        code="invalid_form",
        detail="Send multipart/form-data with one part, the file, in the field 'file'.",
    )


async def _read_file(
    request: Request, seconds: float, *, with_reason: bool
) -> tuple[str, bytes, str | None] | JSONResponse:
    boundary = _boundary(request.headers.get("content-type", ""))
    if boundary is None:
        return _bad_form()
    try:
        async with asyncio.timeout(seconds):
            body = await _body(request)
    except _TooLarge:
        return problem_response(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            title="File too large",
            code=FailureReason.TOO_LARGE.value,
            detail="One stored file can be at most 200 MB.",
        )
    except TimeoutError:
        return problem_response(
            status_code=status.HTTP_408_REQUEST_TIMEOUT,
            title="Upload took too long",
            code="upload_timeout",
            detail="The file did not arrive in time. Try again.",
        )
    reason = take_reason(body, boundary) if with_reason else None
    found = await asyncio.to_thread(form_file, body, boundary)
    return _bad_form() if found is None else (*found, reason)


@dataclass(frozen=True, slots=True)
class StoredFile:
    upload: KnowledgeUpload
    reason: str | None  # as typed: mask it before it goes anywhere


class KnowledgeFiles:
    """Checks one uploaded file and stores it: for the console's upload route and, as another
    instance, for the files employees send in (`knowledge_suggestions`), so both refuse the same
    files. Each instance has its own `_AT_ONCE` slots: employees never hold up the console.

    `stores_for` gives the caller's organisation's store; None (no database configured)
    answers 503. Who may send is the route's to check, before anything is read."""

    def __init__(self, stores_for: StoresFor | None, read_seconds: float = _READ_SECONDS) -> None:
        self.stores_for = stores_for
        self._read_seconds = read_seconds
        self._slots = asyncio.Semaphore(_AT_ONCE)

    async def store(
        self, request: Request, who: Principal, *, with_reason: bool = False
    ) -> StoredFile | JSONResponse:
        if self.stores_for is None:
            return store_problem()
        async with self._slots:  # a caller waiting here has sent nothing held in memory
            found = await _read_file(request, self._read_seconds, with_reason=with_reason)
            if isinstance(found, JSONResponse):
                return found
            filename, data, why = found
            try:
                # A form with no filename is judged by its bytes alone, as the lane allows.
                report = await asyncio.to_thread(admit, data, filename or None, KNOWLEDGE.intake)
            except IngestionError as error:
                reason = error.reason.value
                _log.info("api.knowledge_upload.refused", extra={"utinix.outcome": reason})
                return _refused(error)
            name = masked_name(filename)
            try:
                object_id = await self.stores_for(who).put(
                    data,
                    mime=report.media_type,
                    privacy_class="ORG",
                    display_name=name,
                    created_by=_staff_id(who),
                )
            except ConnectionError:
                _log.warning("api.knowledge_upload.store_unavailable")
                return store_problem()
        _log.info("api.knowledge_upload.stored")
        upload = KnowledgeUpload(
            object_ref=str(object_id),
            name=name.value,
            media_type=report.media_type,
            size_bytes=len(data),
        )
        return StoredFile(upload, why)


async def _writer(request: Request) -> Principal | JSONResponse:
    who = await authenticate(request)
    if isinstance(who, JSONResponse) or who.has_any_role(*WRITERS):
        return who
    return forbidden("Uploading needs the knowledge owner or platform admin role.")


def build_upload_router(files: KnowledgeFiles) -> APIRouter:
    """The console's upload route."""
    router = APIRouter()

    @router.post(
        "/admin/v1/uploads",
        operation_id="uploadKnowledgeFile",
        status_code=status.HTTP_201_CREATED,
        response_model=KnowledgeUpload,
    )
    async def upload_knowledge_file(request: Request) -> KnowledgeUpload | JSONResponse:
        who = await _writer(request)
        if isinstance(who, JSONResponse):
            return who
        stored = await files.store(request, who)
        return stored if isinstance(stored, JSONResponse) else stored.upload

    return router


def store_problem() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="File store unavailable",
        code="storage_unavailable",
        detail="The file store is not answering. Try again later.",
    )
