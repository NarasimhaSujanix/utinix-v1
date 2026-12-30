"""/api/v1/knowledge: the collections behind an employee's answers, how each file was read, and
adding a file to one (#167).

`contracts/openapi/chat.yaml` is the source of truth; the models are hand-written until the
generator lands. Who asks, and the groups they are in, come from the session (I-2); Vault lists
only what the same person's searches can find, in SQL (I-5). Answers carry names, dates, counts
and codes, never a file's text, and nothing here logs a name (I-1).

Adding needs the role it needs in the admin console, and does the same: the file is checked,
stored and queued, and Lens publishes it once it is scanned and read. Its owner sees it in the
collection meanwhile, or why it was not taken; everyone else sees it when it is in force.

Suggesting a file, reviewing one and asking for access wait for ADR 0036.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from datetime import datetime
from typing import Final, Literal

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from utinix.api.auth import authenticate
from utinix.api.ingestion import (
    IngestionRequest,
    JobsFor,
    caller_of,
    parse_id,
    request_fingerprint,
)
from utinix.api.knowledge_uploads import KnowledgeFiles, KnowledgeUpload, writer
from utinix.api.lens_adapters import UNTITLED, to_job
from utinix.api.problems import problem_response
from utinix.keystone import Principal
from utinix.lens.api import IngestionJob, JobState, JobStorePort
from utinix.vault.ports import (
    Caller,
    DocumentReading,
    KnowledgeReader,
    ReadableCollection,
    ReadableDocument,
    ReadingProblem,
    ReadingReview,
)

_log = logging.getLogger("utinix.api.knowledge")

_MAX_DOCS: Final = 500

DocStatus = Literal["live", "processing", "held", "rejected"]
# A file that is not in force yet, as its owner sees it. FAILED is an outage Lens tries again.
_UNDER_WAY: Final[dict[JobState, DocStatus]] = {
    JobState.PENDING: "processing",
    JobState.RUNNING: "processing",
    JobState.FAILED: "processing",
    JobState.HELD: "held",
    JobState.QUARANTINED: "rejected",
}


class KnowledgeConcern(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int | None = None
    problem: ReadingProblem


class KnowledgeDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    type: str | None = None
    status: DocStatus = "live"  # any other is listed to a knowledge owner only
    effective_at: datetime | None = Field(default=None, serialization_alias="effectiveAt")
    version: int | None = None  # absent until a version is in force
    quality: int | None = None  # absent, never 0, for a file without a reading
    pages: int | None = None
    concerns: list[KnowledgeConcern] | None = None
    checked: bool | None = None
    reason: str | None = None  # why it is held or rejected: a code, never text


class KnowledgeCollection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    role: Literal["owner", "reader"]
    count: int
    quality: list[int] | None = None
    docs: list[KnowledgeDoc] | None = None


def _percent(clean: int, parts: int) -> int:
    """Rounded down, as `ReadReport.quality`: 100 means nothing was in doubt."""
    return 100 * clean // parts


def _quality(found: ReadableCollection) -> list[int] | None:
    if not found.parts:
        return None
    pages = _percent(found.clean, found.parts)
    return [pages, _percent(found.tables_clean, found.tables)] if found.tables else [pages]


def _doc(found: ReadableDocument) -> KnowledgeDoc:
    doc = KnowledgeDoc(
        id=str(found.id),
        name=found.name,
        type=_type(found.source_ext),
        effective_at=found.effective_from,
        version=found.version_no,
    )
    if (reading := found.reading) is not None:
        doc.quality = _percent(reading.clean, reading.parts)
        doc.pages = reading.pages
        doc.concerns = [KnowledgeConcern(page=c.page, problem=c.problem) for c in reading.concerns]
        doc.checked = found.accepted
    return doc


def _type(source_ext: str | None) -> str | None:
    return None if source_ext is None else source_ext.upper()


def _under_way(found: DocumentReading) -> KnowledgeDoc | None:
    """The document's newest file, when it is not what people search; None when it is. A new
    version that was refused is said too: the old one stays in force beside it."""
    job = to_job(found.job)
    shown = _UNDER_WAY.get(job.state)
    if shown is None:
        return None
    failure = job.failure if shown != "processing" else None
    return KnowledgeDoc(
        id=job.job_id,
        name=found.file_name or found.title or UNTITLED,
        type=_type(found.job.source_ext),
        status=shown,
        reason=None if failure is None else failure.reason.value,
    )


def _collection(
    found: ReadableCollection, docs: list[KnowledgeDoc] | None = None
) -> KnowledgeCollection:
    return KnowledgeCollection(
        id=str(found.id),
        name=found.name,
        role="owner" if found.owned else "reader",
        count=found.documents,
        quality=_quality(found),
        docs=docs,
    )


def _unavailable() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="Knowledge unavailable",
        code="knowledge_unavailable",
        detail="Collections cannot be read now. Try again later.",
    )


def _not_found() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_404_NOT_FOUND,
        title="No such collection",
        code="collection_not_found",
        detail="There is no collection with this id that you can open.",
    )


def _job(collection_id: uuid.UUID, stored: KnowledgeUpload) -> IngestionJob:
    """The console's request for the same file, so both name the same document: adding a file
    again, from either app, replaces its version instead of making a second one."""
    asked = IngestionRequest(
        collection_id=str(collection_id), object_ref=stored.object_ref, filename=stored.name
    )
    return IngestionJob(
        job_id=str(uuid.uuid4()),
        collection_id=asked.collection_id,
        object_ref=asked.object_ref,
        state=JobState.PENDING,
        filename=asked.filename,
        request_fingerprint=request_fingerprint(asked),
    )


async def _queue(
    jobs: JobStorePort, collection_id: uuid.UUID, stored: KnowledgeUpload
) -> KnowledgeDoc | JSONResponse:
    """Ask Lens to read a stored file into the collection."""
    try:
        queued = await jobs.create(_job(collection_id, stored), idempotency_key=str(uuid.uuid4()))
    except LookupError:  # archived, or the file blocked, since we looked
        return _not_found()
    except ConnectionError:
        _log.warning("api.knowledge.unavailable")
        return _unavailable()
    _log.info("api.knowledge.added")
    return KnowledgeDoc(
        id=queued.job_id,
        name=stored.name,
        type=_type(None if queued.filename is None else queued.filename.rpartition(".")[2]),
        status="processing",
    )


def build_router(
    reader: KnowledgeReader | None,
    files: KnowledgeFiles,
    jobs_for: JobsFor | None = None,
    readings: ReadingReview | None = None,
) -> APIRouter:
    """The routes over Vault's reader; None (no database configured) answers 503.

    `files` and `jobs_for` are the console's own store and queue, for adding a file. `readings`
    lists what is still being read, to a knowledge owner; Vault checks the role again in SQL."""
    router = APIRouter()

    async def bound(
        who: Principal | JSONResponse,
    ) -> tuple[KnowledgeReader, Caller] | JSONResponse:
        if isinstance(who, JSONResponse):
            return who
        if reader is None:
            return _unavailable()
        return reader, replace(caller_of(who), groups=who.groups)

    async def opened(
        who: Principal | JSONResponse, collection_id: str, limit: int
    ) -> tuple[Caller, ReadableCollection, list[ReadableDocument]] | JSONResponse:
        """The collection, when this person can open it. One they cannot looks like none (I-5)."""
        found = await bound(who)
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        wanted = parse_id(collection_id)
        try:
            row = None if wanted is None else await store.collection(caller, wanted, limit)
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return _unavailable()
        return _not_found() if row is None else (caller, *row)

    @router.get(
        "/api/v1/knowledge",
        operation_id="listKnowledge",
        response_model=list[KnowledgeCollection],
        response_model_exclude_none=True,
    )
    async def list_knowledge(request: Request) -> list[KnowledgeCollection] | JSONResponse:
        found = await bound(await authenticate(request))
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        try:
            rows = await store.collections(caller)
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return _unavailable()
        return [_collection(row) for row in rows]

    @router.get(
        "/api/v1/knowledge/{collection_id}",
        operation_id="getKnowledge",
        response_model=KnowledgeCollection,
        response_model_exclude_none=True,
    )
    async def get_knowledge(
        request: Request, collection_id: str
    ) -> KnowledgeCollection | JSONResponse:
        found = await opened(await authenticate(request), collection_id, _MAX_DOCS)
        if isinstance(found, JSONResponse):
            return found
        caller, row, live = found
        waiting: list[DocumentReading] | None = None
        if row.owned and readings is not None:
            try:
                waiting = await readings.documents(caller, row.id, _MAX_DOCS)
            except ConnectionError:
                _log.warning("api.knowledge.unavailable")
                return _unavailable()
        under_way = [doc for d in waiting or [] if (doc := _under_way(d)) is not None]
        return _collection(row, [*under_way, *(_doc(d) for d in live)])

    @router.post(
        "/api/v1/knowledge/{collection_id}/docs",
        operation_id="addKnowledgeDoc",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=KnowledgeDoc,
        response_model_exclude_none=True,
    )
    async def add_knowledge_doc(
        request: Request, collection_id: str
    ) -> KnowledgeDoc | JSONResponse:
        who = await writer(request)
        if isinstance(who, JSONResponse):
            return who
        # Before the body is read: a file for a collection that is not theirs is never stored.
        found = await opened(who, collection_id, 1)
        if isinstance(found, JSONResponse):
            return found
        if jobs_for is None:
            return _unavailable()
        stored = await files.store(request, who)
        return (
            stored
            if isinstance(stored, JSONResponse)
            else await _queue(jobs_for(who), found[1].id, stored)
        )

    return router


__all__ = ["KnowledgeCollection", "KnowledgeConcern", "KnowledgeDoc", "build_router"]
