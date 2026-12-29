"""The /admin/v1/read-quality routes: how well each file was read, and an owner's answer (KN-06).

`contracts/openapi/admin.yaml` is the source of truth; the models are hand-written until the
generator lands, and a contract test fails on drift. Answers carry counts, page numbers and
codes, with the document's title and masked file name: never its text (I-1). Who asks comes from
the session (I-2), and Vault checks the organisation and the role again in SQL (I-5).
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Annotated, Final

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from utinix.api.auth import authenticate, forbidden
from utinix.api.ingestion import (
    READERS,
    IngestionAccepted,
    IngestionStatus,
    caller_of,
    job_not_found,
    parse_id,
    to_status,
)
from utinix.api.lens_adapters import to_job
from utinix.api.problems import problem_response
from utinix.lens.api import JobState
from utinix.vault.ports import (
    READING_OWNERS,
    Caller,
    CollectionReading,
    DocumentReading,
    ReadingKind,
    ReadingProblem,
    ReadingReview,
    RereadOutcome,
)

_log = logging.getLogger("utinix.api.read_quality")

_READ_ONLY: Final = "Read Quality needs the knowledge owner, platform admin or auditor role."
_OWNERS_ONLY: Final = "Answering a reading needs the knowledge owner or platform admin role."


class ReadQualityConcern(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int | None = None  # absent when the file has no pages to name
    problem: ReadingProblem


class ReadQualityReading(BaseModel):
    """How well one file was read. No field could carry a word of it (I-1)."""

    model_config = ConfigDict(extra="forbid")

    job_id: str
    kind: ReadingKind
    pages: int | None = None
    quality: int
    parts: int
    clean: int
    tables: int
    tables_clean: int
    scripts: list[str]
    concerns: list[ReadQualityConcern]
    accepted_at: datetime | None = None


class ReadQualityDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job: IngestionStatus
    title: str | None = None
    file_name: str | None = None
    version_no: int | None = None
    in_force: bool
    reading: ReadQualityReading | None = None


class ReadQualityDocuments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReadQualityDocument]


class ReadQualityCollection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collection_id: str
    name: str
    documents: int
    quality: int | None = None  # absent, never 0, when nothing in it has a reading
    parts: int
    clean: int
    tables: int
    tables_clean: int
    to_check: int


class ReadQualityCollections(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReadQualityCollection]


def _percent(clean: int, parts: int) -> int:
    """Rounded down, as `ReadReport.quality`: 100 means nothing was in doubt."""
    return 100 * clean // parts


def _collection(found: CollectionReading) -> ReadQualityCollection:
    return ReadQualityCollection(
        collection_id=str(found.id),
        name=found.name,
        documents=found.documents,
        quality=_percent(found.clean, found.parts) if found.parts else None,
        parts=found.parts,
        clean=found.clean,
        tables=found.tables,
        tables_clean=found.tables_clean,
        to_check=found.to_check,
    )


def _document(found: DocumentReading) -> ReadQualityDocument:
    reading = found.reading
    return ReadQualityDocument(
        job=to_status(to_job(found.job)),
        title=found.title,
        file_name=found.file_name,
        version_no=found.version_no,
        in_force=found.in_force,
        reading=None
        if reading is None
        else ReadQualityReading(
            job_id=str(found.reading_job),
            kind=reading.kind,
            pages=reading.pages,
            quality=_percent(reading.clean, reading.parts),
            parts=reading.parts,
            clean=reading.clean,
            tables=reading.tables,
            tables_clean=reading.tables_clean,
            scripts=list(reading.scripts),
            concerns=[ReadQualityConcern(page=c.page, problem=c.problem) for c in reading.concerns],
            accepted_at=found.accepted_at,
        ),
    )


def _unavailable() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="Read Quality unavailable",
        code="read_quality_unavailable",
        detail="Read Quality cannot be read or answered now. Try again later.",
    )


def _collection_not_found() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_404_NOT_FOUND,
        title="No such collection",
        code="collection_not_found",
        detail="The collection id is unknown.",
    )


def _not_reread(outcome: RereadOutcome) -> JSONResponse:
    """Why the file was not queued, as the Problem the contract declares."""
    if outcome == "busy":
        return problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Already being read",
            code="document_busy",
            detail="This document has a file waiting, being read or held for a decision.",
        )
    if outcome == "version_ended":
        return problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="No longer in force",
            code="version_ended",
            detail="What this file published is no longer in force: nothing to replace.",
        )
    return job_not_found()


def build_router(  # noqa: PLR0915 - one closure per route; the routes themselves are short
    review: ReadingReview | None,
) -> APIRouter:
    """The routes over Vault's readings; None (no database configured) answers 503. They always
    authenticate: a reading names documents, and an answer needs somebody to have given it."""
    router = APIRouter()

    async def allowed(
        request: Request, roles: tuple[str, ...], denied: str
    ) -> tuple[ReadingReview, Caller] | JSONResponse:
        who = await authenticate(request)
        if isinstance(who, JSONResponse):
            return who
        if not who.has_any_role(*roles):
            return forbidden(denied)
        return _unavailable() if review is None else (review, caller_of(who))

    async def owner(
        request: Request, job_id: str
    ) -> tuple[ReadingReview, Caller, uuid.UUID] | JSONResponse:
        found = await allowed(request, tuple(sorted(READING_OWNERS)), _OWNERS_ONLY)
        if isinstance(found, JSONResponse):
            return found
        parsed = parse_id(job_id)
        return job_not_found() if parsed is None else (*found, parsed)

    @router.get(
        "/admin/v1/read-quality/collections",
        operation_id="listReadQuality",
        response_model=ReadQualityCollections,
        response_model_exclude_none=True,
    )
    async def list_collections(http: Request) -> ReadQualityCollections | JSONResponse:
        found = await allowed(http, READERS, _READ_ONLY)
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        try:
            rows = await store.collections(caller)
        except ConnectionError:
            _log.warning("api.read_quality.unavailable")
            return _unavailable()
        return ReadQualityCollections(items=[_collection(row) for row in rows])

    @router.get(
        "/admin/v1/read-quality/collections/{collection_id}",
        operation_id="getCollectionReadQuality",
        response_model=ReadQualityDocuments,
        response_model_exclude_none=True,
    )
    async def list_documents(
        http: Request, collection_id: str, limit: Annotated[int, Query(ge=1, le=500)] = 200
    ) -> ReadQualityDocuments | JSONResponse:
        found = await allowed(http, READERS, _READ_ONLY)
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        parsed = parse_id(collection_id)
        try:
            rows = None if parsed is None else await store.documents(caller, parsed, limit)
        except ConnectionError:
            _log.warning("api.read_quality.unavailable")
            return _unavailable()
        if rows is None:
            return _collection_not_found()
        return ReadQualityDocuments(items=[_document(row) for row in rows])

    @router.post(
        "/admin/v1/read-quality/jobs/{job_id}/accept",
        operation_id="acceptReading",
        status_code=status.HTTP_204_NO_CONTENT,
        response_model=None,
    )
    async def accept(http: Request, job_id: str) -> Response:
        found = await owner(http, job_id)
        if isinstance(found, JSONResponse):
            return found
        store, caller, job = found
        try:
            known = await store.accept(caller, job)
        except PermissionError:
            # Vault checked the role in SQL and refused (I-5): the session's roles are stale.
            return forbidden(_OWNERS_ONLY)
        except ConnectionError:
            _log.warning("api.read_quality.unavailable")
            return _unavailable()
        if not known:
            return job_not_found()
        _log.info("api.read_quality.accepted")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.post(
        "/admin/v1/read-quality/jobs/{job_id}/reread",
        operation_id="rereadDocument",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=IngestionAccepted,
    )
    async def reread(http: Request, job_id: str) -> IngestionAccepted | JSONResponse:
        found = await owner(http, job_id)
        if isinstance(found, JSONResponse):
            return found
        store, caller, job = found
        try:
            outcome, new_job = await store.reread(caller, job)
        except PermissionError:
            return forbidden(_OWNERS_ONLY)
        except ConnectionError:
            _log.warning("api.read_quality.unavailable")
            return _unavailable()
        # The outcome is one of a fixed set of codes; the job row and the audit keep the ids.
        _log.info("api.read_quality.reread", extra={"utinix.outcome": outcome})
        if new_job is None:
            return _not_reread(outcome)
        return IngestionAccepted(job_id=str(new_job), state=JobState.PENDING)

    return router


__all__ = [
    "ReadQualityCollection",
    "ReadQualityCollections",
    "ReadQualityConcern",
    "ReadQualityDocument",
    "ReadQualityDocuments",
    "ReadQualityReading",
    "build_router",
]
