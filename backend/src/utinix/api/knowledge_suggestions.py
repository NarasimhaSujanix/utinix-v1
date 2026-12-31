"""Files sent in for a knowledge collection, and an owner's decision (#167, ADR 0042).

`contracts/openapi/chat.yaml` is the source of truth.

- `POST /api/v1/knowledge/{id}/docs:suggest`: anyone who can open the collection sends a file.
- `GET /api/v1/knowledge/{id}/review/{did}/content`: that file, to look at before deciding.
- `POST /api/v1/knowledge/{id}/review/{did}`: a knowledge owner approves or refuses it.

What waits is listed by the collection reads (`knowledge`). Until an approval the file is not an
ingestion job, so Lens never reads it and no answer can find it. Who asks comes from the session
(I-2); Vault decides in SQL who may send, see and approve, and that nobody approves their own
(I-5, I-8). The file name and the reason are masked first (I-6) and never logged (I-1).

Owner: Lens (Narasimha), with Vault (Indra) for the store.
"""

from __future__ import annotations

import asyncio
import logging
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Final, Literal
from urllib.parse import quote

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from utinix.api.auth import authenticate, forbidden
from utinix.api.collections_admin import Refusal, admit
from utinix.api.files import caller_for
from utinix.api.knowledge import (
    KnowledgeDoc,
    knowledge_not_found,
    knowledge_unavailable,
    parsed_id,
)
from utinix.api.knowledge_uploads import KnowledgeFiles, StoredFile, store_problem
from utinix.api.lens_adapters import file_extension
from utinix.api.problems import problem_response
from utinix.contracts.text import MaskedText
from utinix.keystone import Principal
from utinix.lens.api import MAX_ATTEMPTS, IngestionJob, JobState, document_family
from utinix.shield import api as shield
from utinix.vault.ports import (
    SUGGESTION_REASON_MAX,
    SUGGESTIONS_WAITING_MAX,
    BlockedFileError,
    Caller,
    CollectionAdmin,
    KnowledgeReader,
    KnowledgeSuggestions,
    NewSuggestion,
    ObjectStore,
    ScanPending,
    Suggestion,
    SuggestionOutcome,
    TooManySuggestionsError,
)

_log = logging.getLogger("utinix.api.knowledge_suggestions")

SUGGEST_PATH: Final = "/api/v1/knowledge/{id}/docs:suggest"
REVIEW_PATH: Final = "/api/v1/knowledge/{id}/review/{did}"
CONTENT_PATH: Final = "/api/v1/knowledge/{id}/review/{did}/content"

READ_SECONDS: Final = 300.0  # 200 MB at about 6 Mbit/s: this route is open to everyone
# Files read from the store at the same time. It does not bound memory: a body is held until the
# caller has taken it, as on `/api/v1/files/{id}/content`.
_AT_ONCE: Final = 2

_CONFLICTS: Final = {
    "self_approval": ("Someone else decides", "You sent this file, so another owner decides."),
    "already_decided": ("Already decided", "Another owner has decided on this file."),
    "blocked": ("File blocked", "The virus scanner blocked this file. It can only be refused."),
}


class KnowledgeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]


class KnowledgeReviewed(BaseModel):
    outcome: Literal["approved", "rejected"]


def _masked_reason(raw: str | None) -> MaskedText | None:
    """On one line, then masked (I-6), then cut to the column's length. In that order: a number
    split over two lines is not seen by the masker, and joining it afterwards would show it.
    Control characters go, as Postgres takes no NUL; joiners stay, as Indian scripts need them."""
    plain = "".join(c for c in raw or "" if c.isspace() or unicodedata.category(c) != "Cc")
    text = shield.mask(" ".join(plain.split())).value[:SUGGESTION_REASON_MAX].strip()
    return MaskedText(text) if text else None


def _new(collection_id: uuid.UUID, stored: StoredFile) -> NewSuggestion:
    """The file as an ingestion job would name it, so that once approved it becomes the next
    version of the same document a console upload of that name would."""
    upload = stored.upload
    job = IngestionJob(
        job_id="",
        collection_id=str(collection_id),
        object_ref=upload.object_ref,
        state=JobState.PENDING,
        filename=upload.name,
    )
    return NewSuggestion(
        collection_id=collection_id,
        object_id=uuid.UUID(upload.object_ref),
        doc_family_id=document_family(job),
        source_ext=file_extension(upload.name),
        file_name=MaskedText(upload.name),
        reason=_masked_reason(stored.reason),
        max_attempts=MAX_ATTEMPTS + 1,  # as `VaultJobStore.create` asks for
    )


def _sent(row: Suggestion) -> KnowledgeDoc:
    """What waits, as it is kept: the same bytes sent again keep the first name and reason."""
    return KnowledgeDoc(
        id=str(row.id),
        name=row.file_name,
        type=None if row.source_ext is None else row.source_ext.upper(),
        status="review",
        reason=row.reason,
    )


def _too_many() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        title="Too many files waiting",
        code="too_many_waiting",
        detail=f"{SUGGESTIONS_WAITING_MAX} of your files wait. Try again once some are decided.",
    )


def _refused(outcome: SuggestionOutcome) -> JSONResponse:
    if outcome not in _CONFLICTS:
        return knowledge_not_found()
    title, detail = _CONFLICTS[outcome]
    return problem_response(
        status_code=status.HTTP_409_CONFLICT,
        title=title,
        code="file_blocked" if outcome == "blocked" else outcome,
        detail=detail,
    )


def _blocked() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_403_FORBIDDEN,
        title="File blocked",
        code="file_blocked",
        detail="The virus scanner blocked this file.",
    )


def _one_at_a_time() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        title="One file at a time",
        code="upload_in_progress",
        detail="Another file of yours is still being sent. Try again when it is done.",
    )


async def _waiting(
    store: KnowledgeSuggestions, caller: Caller, collection_id: uuid.UUID, wanted: uuid.UUID
) -> Suggestion | None:
    row = await store.one(caller, collection_id, wanted)
    return row if row is not None and row.status == "waiting" else None


async def _bytes(objects: ObjectStore, object_id: uuid.UUID) -> bytes | JSONResponse:
    try:
        return await objects.get(object_id)
    except LookupError:
        return knowledge_not_found()
    except ScanPending:
        return problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Still checking this file",
            code="file_not_ready",
            detail="The virus scan has not finished yet. Try again shortly.",
        )
    except PermissionError:
        return _blocked()
    except ConnectionError:
        return store_problem()


def _attachment(name: str, data: bytes) -> Response:
    """Always an attachment, never rendered here: nosniff and a sandboxing CSP (ADR 0014)."""
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )


@dataclass(frozen=True, slots=True)
class _Routes:
    reader: KnowledgeReader | None
    suggestions: KnowledgeSuggestions | None
    files: KnowledgeFiles
    collections: CollectionAdmin | None
    sending: set[tuple[uuid.UUID, str]] = field(default_factory=set[tuple[uuid.UUID, str]])
    downloads: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(_AT_ONCE))

    async def _bound(
        self, request: Request
    ) -> tuple[Principal, KnowledgeReader, KnowledgeSuggestions] | JSONResponse:
        who = await authenticate(request)
        if isinstance(who, JSONResponse):
            return who
        if self.reader is None or self.suggestions is None:
            return knowledge_unavailable()
        return who, self.reader, self.suggestions

    async def suggest(  # noqa: PLR0911 - one return per documented answer
        self, request: Request, id: str
    ) -> KnowledgeDoc | JSONResponse:
        found = await self._bound(request)
        if isinstance(found, JSONResponse):
            return found
        who, collections, store = found
        caller, collection_id = caller_for(who), parsed_id(id)
        person = (who.org_id, who.user_id)
        if person in self.sending:
            return _one_at_a_time()
        self.sending.add(person)
        try:
            # Before the body is read, so that nothing is stored for a collection that is not
            # theirs, or past their limit. The database has the last word on both.
            if collection_id is None or await collections.collection(caller, collection_id) is None:
                return knowledge_not_found()
            if await store.waiting(caller) >= SUGGESTIONS_WAITING_MAX:
                return _too_many()
            stored = await self.files.store(request, who, with_reason=True)
            if isinstance(stored, JSONResponse):
                return stored
            new = _new(collection_id, stored)
            made = await store.suggest(caller, new)
            row = None if made is None else await store.one(caller, collection_id, made)
        except TooManySuggestionsError:
            return _too_many()
        except BlockedFileError:  # the same bytes were sent, and blocked, before
            return _blocked()
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return knowledge_unavailable()
        finally:
            self.sending.discard(person)
        _log.info("api.knowledge.suggested")
        # None: the collection was archived since we looked.
        return knowledge_not_found() if row is None else _sent(row)

    async def _admitted(
        self, who: Principal, collection_id: uuid.UUID, suggestion_id: uuid.UUID
    ) -> date | None:
        """The effective date the collection gives the file, or its `Refusal`: the console's
        "What to include" rules (AD-KN-02) hold for a file sent in as well. A file that is not
        this owner's to decide is left to `decide`, which says why."""
        assert self.suggestions is not None  # noqa: S101 - `_bound` answered 503 already
        if self.collections is None:
            return None
        row = await _waiting(self.suggestions, caller_for(who), collection_id, suggestion_id)
        if row is None or row.mine:
            return None
        return await admit(
            self.collections,
            who,
            collection_ref=str(collection_id),
            object_ref=str(row.object_id),
            filename=row.file_name,
            effective_from=None,
        )

    async def review(  # noqa: PLR0911 - one return per documented answer
        self, request: Request, id: str, did: str, body: KnowledgeDecision
    ) -> KnowledgeReviewed | JSONResponse:
        found = await self._bound(request)
        if isinstance(found, JSONResponse):
            return found
        who, _, store = found
        collection_id, suggestion_id = parsed_id(id), parsed_id(did)
        if collection_id is None or suggestion_id is None:
            return knowledge_not_found()
        try:
            approve = body.decision == "approve"
            start = await self._admitted(who, collection_id, suggestion_id) if approve else None
            outcome = await store.decide(
                caller_for(who), collection_id, suggestion_id, approve=approve, effective_from=start
            )
        except Refusal as refused:
            return refused.response()
        except PermissionError:
            return forbidden("Deciding needs the knowledge owner role.")
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return knowledge_unavailable()
        _log.info("api.knowledge.reviewed", extra={"utinix.outcome": outcome})
        if outcome == "approved" or outcome == "rejected":  # noqa: PLR1714 - narrows the type
            return KnowledgeReviewed(outcome=outcome)
        return _refused(outcome)

    async def content(self, request: Request, id: str, did: str) -> Response:
        found = await self._bound(request)
        if isinstance(found, JSONResponse):
            return found
        who, _, store = found
        if self.files.stores_for is None:
            return store_problem()
        collection_id, wanted = parsed_id(id), parsed_id(did)
        if collection_id is None or wanted is None:
            return knowledge_not_found()
        try:
            row = await _waiting(store, caller_for(who), collection_id, wanted)
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return knowledge_unavailable()
        if row is None:
            return knowledge_not_found()
        async with self.downloads:
            data = await _bytes(self.files.stores_for(who), row.object_id)
        return data if isinstance(data, JSONResponse) else _attachment(row.file_name, data)


def build_router(
    reader: KnowledgeReader | None,
    suggestions: KnowledgeSuggestions | None,
    files: KnowledgeFiles,
    collections: CollectionAdmin | None = None,
) -> APIRouter:
    """Over Vault's stores; None (no database configured) answers 503. `collections` is Vault's
    collection store, whose settings an approved file must meet; None approves as it is."""
    routes = _Routes(reader, suggestions, files, collections)
    router = APIRouter()
    router.post(
        SUGGEST_PATH,
        operation_id="suggestKnowledgeDoc",
        status_code=status.HTTP_202_ACCEPTED,
        response_model=KnowledgeDoc,
        response_model_exclude_none=True,
    )(routes.suggest)
    router.post(REVIEW_PATH, operation_id="reviewKnowledgeDoc", response_model=KnowledgeReviewed)(
        routes.review
    )
    router.get(CONTENT_PATH, operation_id="downloadKnowledgeSuggestion")(routes.content)
    return router


__all__ = ["KnowledgeDecision", "KnowledgeReviewed", "build_router"]
