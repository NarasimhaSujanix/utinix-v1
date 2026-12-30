"""The /api/v1/files and /admin/v1/files routes: each person's own file space (Utinix Files).

`contracts/openapi/chat.yaml` (tag `files`) and `admin.yaml` are the source of truth; the
models below mirror them by hand until `make contracts` generates them.

Who is asking comes from the verified session only (I-2): the routes turn the `Principal` into
Vault's `Caller` (organisation, user, groups, roles) and Vault's row-level security decides
the rest. Names are masked at ingress by Shield (I-6) and travel in a header, never a URL, so
they stay out of access logs (I-1). Without file services configured, every route answers
503 `files_disabled`: the capability is off and the app hides itself.

Owner: Weave's folder; written with Vault (Indra) for the file space.
"""

from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, BinaryIO, Final, Literal, cast
from urllib.parse import quote, unquote
from uuid import UUID, uuid5

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from utinix.api.auth import authenticate, require_permission
from utinix.api.problems import problem_response
from utinix.keystone import Permission, Principal
from utinix.lens.api import detect_type, refine_container
from utinix.shield import api as shield
from utinix.vault.ports import (
    Caller,
    FileEntry,
    FileExistsInFolderError,
    FileNotReadyError,
    FileShare,
    FileSpace,
    QuotaExceededError,
)

_log = logging.getLogger("utinix.api.files")

MAX_UPLOAD_BYTES = 200 * 1024 * 1024  # vault MAX_OBJECT_BYTES
# Telling DOCX from a plain ZIP reads the whole file: only up to the size a chat accepts, and one
# file at a time, so uploads never fill memory. A larger package stays application/zip.
MAX_REFINE_BYTES: Final = 50 * 1024 * 1024
_refining = asyncio.Semaphore(1)


@dataclass(frozen=True, slots=True)
class FileServices:
    """`space_for(org_id)` builds that organisation's `FileSpace` (Vault). `store` and
    `file_flow` are the server's `UTINIX_OBJECT_STORE` and `UTINIX_FILE_FLOW`, shown to admins
    on the Utinix Storage card. Uploads are spooled to `spool`, a private folder on disk (the
    system's temporary folder when unset, which may be memory on some servers)."""

    space_for: Callable[[UUID], FileSpace]
    store: Literal["seaweedfs", "local"] = "local"
    file_flow: Literal["normal", "lens"] = "normal"
    spool: Path | None = None


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class FileItem(_Model):
    id: UUID
    parent_id: UUID | None = Field(None, alias="parentId")
    kind: Literal["folder", "file"]
    name: str
    access: Literal["owner", "edit", "view"]
    owner_is_me: bool = Field(alias="ownerIsMe")
    size: int | None = None
    mime: str | None = None
    scan: Literal["pending", "clean", "blocked"] | None = None
    reading: Literal["reading", "read", "failed"] | None = None
    shared: bool
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    trashed_at: datetime | None = Field(None, alias="trashedAt")


class FolderListing(_Model):
    folder: FileItem | None = None
    path: list[FileItem]
    items: list[FileItem]


class NewFolder(_Model):
    name: str = Field(min_length=1, max_length=255)
    folder: UUID | None = None


class FilePatch(_Model):
    name: str | None = Field(None, min_length=1, max_length=255)
    folder: UUID | None = None


class FileShareOut(_Model):
    id: UUID
    access: Literal["view", "edit"]
    person_id: UUID | None = Field(None, alias="personId")
    person_name: str | None = Field(None, alias="personName")
    group: str | None = None
    created_at: datetime = Field(alias="createdAt")


class NewFileShare(_Model):
    access: Literal["view", "edit"]
    person_id: UUID | None = Field(None, alias="personId")
    group: str | None = Field(None, min_length=1, max_length=200)


class DirectoryMatchOut(_Model):
    kind: Literal["person", "group"]
    name: str
    id: UUID | None = None


class SpaceUsageOut(_Model):
    files: int
    bytes: int
    trashed_bytes: int = Field(alias="trashedBytes")
    bytes_limit: int = Field(alias="bytesLimit")


class UserFileUsage(_Model):
    user_id: UUID = Field(alias="userId")
    name: str | None = None
    files: int
    bytes: int
    trashed_bytes: int = Field(alias="trashedBytes")
    bytes_limit: int = Field(alias="bytesLimit")


class QuotaIn(_Model):
    bytes_limit: int = Field(alias="bytesLimit", ge=0)


def caller_for(principal: Principal) -> Caller:
    """Vault's caller from the verified session. Keystone's `user_id` is the staff record's
    UUID; the dev principal's string name maps to a stable UUID (as for chats)."""
    try:
        user = UUID(principal.user_id)
    except ValueError:
        user = uuid5(principal.org_id, principal.user_id)
    return Caller(principal.org_id, user, principal.roles, principal.groups)


def _item(entry: FileEntry, me: UUID | None) -> FileItem:
    return FileItem(
        id=entry.id,
        parentId=entry.parent_id,
        kind=entry.kind,
        name=entry.name.value,
        access=entry.access,
        ownerIsMe=entry.owner_id == me,
        size=entry.size_bytes,
        mime=entry.mime,
        scan=entry.scan,
        reading=entry.reading,
        shared=entry.shared,
        createdAt=entry.created_at,
        updatedAt=entry.updated_at,
        trashedAt=entry.trashed_at,
    )


def _share(share: FileShare) -> FileShareOut:
    return FileShareOut(
        id=share.id,
        access=share.access,
        personId=share.user_id,
        personName=share.user_name,
        group=share.group,
        createdAt=share.created_at,
    )


def _json(model: BaseModel | list[BaseModel], status_code: int = 200) -> JSONResponse:
    # Optional fields the contract does not allow as null (DirectoryMatch.id) are left out.
    def dump(m: BaseModel) -> object:
        return m.model_dump(
            mode="json", by_alias=True, exclude_none=isinstance(m, DirectoryMatchOut)
        )

    body: object = [dump(m) for m in model] if isinstance(model, list) else dump(model)
    return JSONResponse(body, status_code=status_code, headers={"Cache-Control": "no-store"})


def _problem(status_code: int, code: str, title: str, detail: str) -> JSONResponse:
    return problem_response(status_code=status_code, title=title, code=code, detail=detail)


def _not_found() -> JSONResponse:
    return _problem(404, "not_found", "Not found", "No such file or folder, or not yours to see.")


def _name_taken() -> JSONResponse:
    return _problem(409, "name_taken", "Name already used",
                    "Another item in that folder has this name.")  # fmt: skip


def _invalid_name() -> JSONResponse:
    return _problem(422, "invalid_name", "Invalid name",
                    "A name is 1 to 255 characters, without slashes or controls.")  # fmt: skip


def _disabled() -> JSONResponse:
    return _problem(503, "files_disabled", "Files are not enabled",
                    "This server has no file space configured.")  # fmt: skip


async def _context(request: Request) -> tuple[FileSpace, Caller] | JSONResponse:
    services: FileServices | None = getattr(request.app.state, "files", None)
    if services is None:
        return _disabled()
    who = await authenticate(request)
    if isinstance(who, JSONResponse):
        return who
    caller = caller_for(who)
    return services.space_for(caller.org_id), caller


def _masked_name(raw: str) -> str | None:
    name = " ".join(shield.mask(raw).value.split())
    return name if 1 <= len(name) <= 255 else None


def _file_name(raw: str) -> str | None:
    """The masked name, or None when Vault would refuse it. Checked before the body is read."""
    name = _masked_name(raw)
    if name is None or name in {".", ".."} or any(c in "/\\" or ord(c) < 0x20 for c in name):
        return None
    return name


class _TooLargeError(Exception):
    pass


async def _spool(request: Request, into: BinaryIO) -> int:
    """The request body onto disk, refused as soon as it passes the limit. Returns its size."""
    size = 0
    async for part in request.stream():
        size += len(part)
        if size > MAX_UPLOAD_BYTES:
            raise _TooLargeError
        await asyncio.to_thread(into.write, part)
    return size


async def _media_type(body: BinaryIO, size: int, filename: str) -> str:
    """The type from the bytes, the name only as a tiebreak; the client's Content-Type is never
    used (as in `api/uploads.py`)."""

    def read(limit: int = -1) -> bytes:
        body.seek(0, os.SEEK_SET)
        return body.read(limit)

    detected = detect_type(await asyncio.to_thread(read, 8192), filename)
    if detected.media_type == "application/zip" and size <= MAX_REFINE_BYTES:
        async with _refining:
            detected = await asyncio.to_thread(lambda: refine_container(read(), detected))
    return detected.media_type


router = APIRouter()


@router.get("/api/v1/files", operation_id="listFiles")
async def list_files(request: Request, folder: Annotated[UUID | None, Query()] = None) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    try:
        items = await space.children(who, folder)
    except LookupError:
        return _not_found()
    path = await space.path(who, folder) if folder is not None else []
    return _json(
        FolderListing(
            folder=_item(path[-1], who.user_id) if path else None,
            path=[_item(p, who.user_id) for p in path],
            items=[_item(i, who.user_id) for i in items],
        )
    )


@router.post("/api/v1/files", operation_id="uploadToFiles")
async def upload(  # noqa: PLR0911 - one return per documented answer
    request: Request,
    x_file_name: Annotated[str, Header(alias="X-File-Name", min_length=1, max_length=1024)],
    folder: Annotated[UUID | None, Query()] = None,
) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
        return _problem(413, "too_large", "File too large", "Files are limited to 200 MB.")
    filename = unquote(x_file_name)
    name = _file_name(filename)
    if name is None:
        return _invalid_name()
    spool: Path | None = request.app.state.files.spool
    try:
        with tempfile.TemporaryFile(dir=spool) as opened:
            body = cast("BinaryIO", opened)
            size = await _spool(request, body)
            mime = await _media_type(body, size, filename)
            entry_id = await space.add_file(who, folder, shield.mask(name), body, mime)
    except _TooLargeError:
        return _problem(413, "too_large", "File too large", "Files are limited to 200 MB.")
    except ValueError:
        return _invalid_name()
    except LookupError:
        return _not_found()
    except PermissionError:
        return _problem(403, "view_only", "View only", "This folder is shared with you to view.")
    except FileExistsInFolderError:
        return _name_taken()
    except QuotaExceededError:
        return _problem(413, "quota_exceeded", "Storage full",
                        "This upload would go past the storage limit.")  # fmt: skip
    entry = await space.get(who, entry_id)
    if entry is None:  # pragma: no cover - just written by this caller
        return _not_found()
    _log.info("files.uploaded", extra={"utinix.bytes": size})
    return _json(_item(entry, who.user_id), 201)


@router.post("/api/v1/files/folders", operation_id="createFolder")
async def create_folder(  # noqa: PLR0911 - one return per documented answer
    request: Request, body: NewFolder
) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    name = _masked_name(body.name)
    if name is None:
        return _problem(422, "invalid_name", "Invalid name", "A name is 1 to 255 characters.")
    try:
        entry_id = await space.create_folder(who, body.folder, shield.mask(name))
    except LookupError:
        return _not_found()
    except PermissionError:
        return _problem(403, "view_only", "View only", "This folder is shared with you to view.")
    except FileExistsInFolderError:
        return _name_taken()
    except ValueError:
        return _problem(422, "invalid_name", "Invalid name",
                        "A name is 1 to 255 characters, without slashes.")  # fmt: skip
    entry = await space.get(who, entry_id)
    return _json(_item(entry, who.user_id), 201) if entry else _not_found()


@router.get("/api/v1/files/shared", operation_id="listSharedWithMe")
async def shared_with_me(request: Request) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    items: list[BaseModel] = [_item(e, who.user_id) for e in await space.shared_with_me(who)]
    return _json(items)


@router.get("/api/v1/files/trash", operation_id="listTrash")
async def trash_list(request: Request) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    items: list[BaseModel] = [_item(e, who.user_id) for e in await space.trashed(who)]
    return _json(items)


@router.get("/api/v1/files/usage", operation_id="getFileUsage")
async def usage(request: Request) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    u = await space.usage(who)
    return _json(
        SpaceUsageOut(
            files=u.files, bytes=u.bytes, trashedBytes=u.trashed_bytes, bytesLimit=u.bytes_limit
        )
    )


@router.get("/api/v1/files/directory", operation_id="searchFileDirectory")
async def directory(
    request: Request, q: Annotated[str, Query(min_length=1, max_length=100)]
) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    matches: list[BaseModel] = [
        DirectoryMatchOut(kind=m.kind, name=m.name, id=m.id) for m in await space.directory(who, q)
    ]
    return _json(matches)


@router.get("/api/v1/files/{entry_id}", operation_id="getFile")
async def get_file(request: Request, entry_id: UUID) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    entry = await space.get(who, entry_id)
    return _json(_item(entry, who.user_id)) if entry else _not_found()


@router.patch("/api/v1/files/{entry_id}", operation_id="updateFile")
async def update_file(  # noqa: PLR0911 - one return per documented answer
    request: Request, entry_id: UUID, body: FilePatch
) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    try:
        if body.name is not None:
            name = _masked_name(body.name)
            if name is None or not await space.rename(who, entry_id, shield.mask(name)):
                return _not_found() if name else _problem(
                    422, "invalid_name", "Invalid name", "A name is 1 to 255 characters."
                )  # fmt: skip
        if "folder" in body.model_fields_set and not await space.move(who, entry_id, body.folder):
            return _not_found()
    except LookupError:
        return _not_found()
    except FileExistsInFolderError:
        return _name_taken()
    except ValueError:
        return _problem(422, "invalid_move", "Cannot move there",
                        "A folder cannot move into itself, and names have no slashes.")  # fmt: skip
    entry = await space.get(who, entry_id)
    return _json(_item(entry, who.user_id)) if entry else _not_found()


@router.delete("/api/v1/files/{entry_id}", operation_id="trashFile")
async def trash_file(request: Request, entry_id: UUID) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    return Response(status_code=204) if await space.trash(who, entry_id) else _not_found()


@router.post("/api/v1/files/{entry_id}:restore", operation_id="restoreFile")
async def restore_file(request: Request, entry_id: UUID) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    try:
        if not await space.restore(who, entry_id):
            return _not_found()
    except FileExistsInFolderError:
        return _name_taken()
    entry = await space.get(who, entry_id)
    return _json(_item(entry, who.user_id)) if entry else _not_found()


@router.get("/api/v1/files/{entry_id}/content", operation_id="downloadFile")
async def download(request: Request, entry_id: UUID) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    try:
        entry, data = await space.read(who, entry_id)
    except LookupError:
        return _not_found()
    except FileNotReadyError:
        return _problem(409, "file_not_ready", "Still checking this file",
                        "The virus scan has not finished yet. Try again shortly.")  # fmt: skip
    except PermissionError:
        return _problem(403, "file_blocked", "File blocked", "The virus scanner blocked this file.")
    # Always an attachment, never rendered here: nosniff and a sandboxing CSP (ADR 0014).
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(entry.name.value)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/api/v1/files/{entry_id}/shares", operation_id="listFileShares")
async def list_shares(request: Request, entry_id: UUID) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    shares: list[BaseModel] = [_share(s) for s in await space.shares(who, entry_id)]
    return _json(shares)


@router.post("/api/v1/files/{entry_id}/shares", operation_id="shareFile")
async def share_file(request: Request, entry_id: UUID, body: NewFileShare) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    if (body.person_id is None) == (body.group is None):
        return _problem(422, "invalid_share", "Choose one",
                        "Share with one person or one group.")  # fmt: skip
    try:
        share_id = await space.share(
            who, entry_id, body.access, user_id=body.person_id, group=body.group
        )
    except PermissionError:
        return _not_found() if await space.get(who, entry_id) is None else _problem(
            403, "forbidden", "Not allowed", "Only the owner can share this."
        )  # fmt: skip
    except ValueError as invalid:
        return _problem(422, "invalid_share", "Cannot share", str(invalid))
    shares = {s.id: s for s in await space.shares(who, entry_id)}
    return _json(_share(shares[share_id]), 201)


@router.delete("/api/v1/files/shares/{share_id}", operation_id="unshareFile")
async def unshare_file(request: Request, share_id: UUID) -> Response:
    found = await _context(request)
    if isinstance(found, JSONResponse):
        return found
    space, who = found
    return Response(status_code=204) if await space.unshare(who, share_id) else _not_found()


async def _admin(request: Request, permission: Permission) -> tuple[FileSpace, Caller] | Response:
    services: FileServices | None = getattr(request.app.state, "files", None)
    if services is None:
        return _disabled()
    who = await require_permission(request, permission)
    if isinstance(who, JSONResponse):
        return who
    caller = caller_for(who)
    return services.space_for(caller.org_id), caller


@router.get("/admin/v1/files/usage", operation_id="listFileUsage")
async def admin_usage(request: Request) -> Response:
    found = await _admin(request, Permission.VIEW_DASHBOARDS)
    if isinstance(found, Response):
        return found
    space, who = found
    if who.roles.isdisjoint({"platform_admin", "auditor"}):
        return _problem(403, "forbidden", "Not allowed", "Your roles do not allow this request.")
    rows: list[BaseModel] = [
        UserFileUsage(
            userId=u.user_id, name=u.name, files=u.files, bytes=u.bytes,
            trashedBytes=u.trashed_bytes, bytesLimit=u.bytes_limit,
        )
        for u in await space.usage_by_user(who)
    ]  # fmt: skip
    return _json(rows)


class StorageInfo(_Model):
    store: Literal["seaweedfs", "local"]
    file_flow: Literal["normal", "lens"] = Field(alias="fileFlow")


@router.get("/admin/v1/files/storage", operation_id="getFileStorage")
async def admin_storage(request: Request) -> Response:
    """Which store holds the files and whether chat files are read, for platform admins and
    auditors. Setting names only: no endpoint, bucket, path or key (I-1)."""
    found = await _admin(request, Permission.VIEW_DASHBOARDS)
    if isinstance(found, Response):
        return found
    _, who = found
    if who.roles.isdisjoint({"platform_admin", "auditor"}):
        return _problem(403, "forbidden", "Not allowed", "Your roles do not allow this request.")
    services: FileServices = request.app.state.files
    return _json(StorageInfo(store=services.store, fileFlow=services.file_flow))


@router.put("/admin/v1/files/quotas/{user_id}", operation_id="setFileQuota")
async def set_quota(request: Request, user_id: UUID, body: QuotaIn) -> Response:
    found = await _admin(request, Permission.MANAGE_USERS)
    if isinstance(found, Response):
        return found
    space, who = found
    try:
        await space.set_quota(who, user_id, body.bytes_limit)
    except PermissionError:
        return _problem(403, "forbidden", "Not allowed", "Only a platform admin sets limits.")
    return Response(status_code=204)
