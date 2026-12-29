"""GET /api/v1/knowledge: the collections behind an employee's answers, and how each file was
read (#167).

`contracts/openapi/chat.yaml` is the source of truth; the models are hand-written until the
generator lands. Who asks, and the groups they are in, come from the session (I-2); Vault lists
only what the same person's searches can find, in SQL (I-5). Answers carry names, dates, counts
and codes, never a file's text, and nothing here logs a name (I-1).

Reading only. Suggesting a file, reviewing one and asking for access wait for ADR 0036; files are
added in the admin console.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime
from typing import Final, Literal

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from utinix.api.auth import authenticate
from utinix.api.ingestion import caller_of, parse_id
from utinix.api.problems import problem_response
from utinix.vault.ports import (
    Caller,
    KnowledgeReader,
    ReadableCollection,
    ReadableDocument,
    ReadingProblem,
)

_log = logging.getLogger("utinix.api.knowledge")

_MAX_DOCS: Final = 500


class KnowledgeConcern(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int | None = None
    problem: ReadingProblem


class KnowledgeDoc(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    type: str | None = None
    status: Literal["live"] = "live"  # only what is in force is listed
    effective_at: datetime | None = Field(default=None, serialization_alias="effectiveAt")
    version: int
    quality: int | None = None  # absent, never 0, for a file without a reading
    pages: int | None = None
    concerns: list[KnowledgeConcern] | None = None
    checked: bool | None = None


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
        type=None if found.source_ext is None else found.source_ext.upper(),
        effective_at=found.effective_from,
        version=found.version_no,
    )
    if (reading := found.reading) is not None:
        doc.quality = _percent(reading.clean, reading.parts)
        doc.pages = reading.pages
        doc.concerns = [KnowledgeConcern(page=c.page, problem=c.problem) for c in reading.concerns]
        doc.checked = found.accepted
    return doc


def _collection(
    found: ReadableCollection, docs: list[ReadableDocument] | None = None
) -> KnowledgeCollection:
    return KnowledgeCollection(
        id=str(found.id),
        name=found.name,
        role="owner" if found.owned else "reader",
        count=found.documents,
        quality=_quality(found),
        docs=None if docs is None else [_doc(d) for d in docs],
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


def build_router(reader: KnowledgeReader | None) -> APIRouter:
    """The routes over Vault's reader; None (no database configured) answers 503."""
    router = APIRouter()

    async def bound(request: Request) -> tuple[KnowledgeReader, Caller] | JSONResponse:
        who = await authenticate(request)
        if isinstance(who, JSONResponse):
            return who
        if reader is None:
            return _unavailable()
        return reader, replace(caller_of(who), groups=who.groups)

    @router.get(
        "/api/v1/knowledge",
        operation_id="listKnowledge",
        response_model=list[KnowledgeCollection],
        response_model_exclude_none=True,
    )
    async def list_knowledge(request: Request) -> list[KnowledgeCollection] | JSONResponse:
        found = await bound(request)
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
        found = await bound(request)
        if isinstance(found, JSONResponse):
            return found
        store, caller = found
        wanted = parse_id(collection_id)
        try:
            row = None if wanted is None else await store.collection(caller, wanted, _MAX_DOCS)
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return _unavailable()
        return _not_found() if row is None else _collection(*row)

    return router


__all__ = ["KnowledgeCollection", "KnowledgeConcern", "KnowledgeDoc", "build_router"]
