"""The /api/v1/knowledge reads: the chat app's Knowledge section.

`contracts/openapi/chat.yaml` is the source of truth. These Pydantic models are hand-written
only because the generator does not exist yet; a contract test asserts they match the YAML.

- `GET /api/v1/knowledge`: the knowledge collections the caller may read, by name.
- `GET /api/v1/knowledge/{id}`: one of them, with its published documents in `docs`.
- `GET /api/v1/knowledge/{id}/docs`: only those documents, newest first.

A collection is readable when its audience groups (the groups every chunk is published to)
overlap the groups of the caller's verified session (I-2), the same rule retrieval applies to
answers. Vault enforces it in SQL with row-level security (I-5); nothing here filters. Roles
give no extra reach: an admin reads in the admin console. Only documents with a version in
force now are listed. Fields there is no data for yet are empty or zero, never made up.

The other knowledge operations in the contract (search, add, suggest, review, access requests)
are not served; the chat app hides what calls them. Collection names and document titles are
user text: nothing here logs them (I-1).

Owner: Vault (Indra), with Converse chat (Ajith) for the screens.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Final, Literal

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from utinix.api.auth import authenticate
from utinix.api.files import caller_for
from utinix.api.problems import problem_response
from utinix.vault.ports import (
    Caller,
    KnowledgeReader,
    PrivacyClass,
    PublishedDocument,
    ReadableCollection,
)

_log = logging.getLogger("utinix.api.knowledge")

LIST_PATH: Final = "/api/v1/knowledge"
DETAIL_PATH: Final = "/api/v1/knowledge/{id}"
DOCS_PATH: Final = "/api/v1/knowledge/{id}/docs"

Sensitivity = Literal["internal", "restricted"]
Role = Literal["owner", "editor", "reader", "none"]

# The chat app knows two words. Public collections read as internal (the milder claim would be
# wrong the other way); personal and consumer data read as restricted.
SENSITIVITY: Final[dict[PrivacyClass, Sensitivity]] = {
    "PUB": "internal",
    "ORG": "internal",
    "RST": "restricted",
    "PER": "restricted",
    "CPI": "restricted",
}


# ---- response models (chat.yaml components) -------------------------------------------------


class UserRef(BaseModel):
    id: str
    name: str


class KnowledgeSource(BaseModel):
    icon: str
    name: str
    path: str
    schedule: str


class KnowledgeDoc(BaseModel):
    id: str
    name: str
    status: Literal["live"]
    effectiveAt: datetime
    updatedAt: datetime
    pages: int | None = None


class KnowledgeCollection(BaseModel):
    id: str
    name: str
    owner: UserRef | None = None
    editors: list[UserRef]
    sensitivity: Sensitivity
    noAccess: bool
    count: int
    updatedAt: datetime
    role: Role
    sources: list[KnowledgeSource]
    usedBy: list[str]
    reviewCount: int
    mySuggestions: list[str]
    quality: list[float]
    docs: list[KnowledgeDoc] | None = None
    review: list[KnowledgeDoc] | None = None


class KnowledgePage(BaseModel):
    items: list[KnowledgeCollection]


class KnowledgeDocPage(BaseModel):
    items: list[KnowledgeDoc]


# ---- mapping --------------------------------------------------------------------------------


def _doc(row: PublishedDocument) -> KnowledgeDoc:
    return KnowledgeDoc(
        id=str(row.id),
        name=row.title,
        status="live",
        effectiveAt=row.effective_from,
        updatedAt=row.published_at,
        pages=row.page_count,
    )


def _collection(
    row: ReadableCollection, caller: Caller, docs: list[PublishedDocument] | None = None
) -> KnowledgeCollection:
    owner = None
    if row.owner_user_id is not None and row.owner_name:
        owner = UserRef(id=str(row.owner_user_id), name=row.owner_name)
    mine = caller.user_id is not None and row.owner_user_id == caller.user_id
    return KnowledgeCollection(
        id=str(row.id),
        name=row.name,
        owner=owner,
        editors=[],
        sensitivity=SENSITIVITY[row.privacy_class],
        noAccess=False,
        count=row.documents,
        updatedAt=row.updated_at,
        role="owner" if mine else "reader",
        sources=[],
        usedBy=[],
        reviewCount=0,
        mySuggestions=[],
        quality=[],
        # The single-collection read carries its documents; the list does not.
        docs=None if docs is None else [_doc(d) for d in docs],
        review=None if docs is None else [],
    )


# ---- problems -------------------------------------------------------------------------------


def _unavailable() -> JSONResponse:
    return problem_response(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="Knowledge unavailable",
        code="knowledge_unavailable",
        detail="Knowledge collections cannot be read now. Try again later.",
    )


def _not_found() -> JSONResponse:
    # Unknown and not readable are the same answer: the caller learns nothing (fail closed).
    return problem_response(
        status_code=status.HTTP_404_NOT_FOUND,
        title="No such collection",
        code="not_found",
        detail="There is no collection with this id that you can read.",
    )


# ---- routes ---------------------------------------------------------------------------------


def build_router(store: KnowledgeReader | None) -> APIRouter:
    """The knowledge reads over Vault's store; None (no database configured) answers 503.
    They always authenticate first, so an anonymous caller gets 401 either way."""
    router = APIRouter()

    async def caller(request: Request) -> tuple[KnowledgeReader, Caller] | JSONResponse:
        who = await authenticate(request)
        if isinstance(who, JSONResponse):
            return who
        return _unavailable() if store is None else (store, caller_for(who))

    @router.get(
        LIST_PATH,
        operation_id="listKnowledge",
        response_model=KnowledgePage,
        response_model_exclude_none=True,
    )
    async def list_knowledge(http: Request) -> KnowledgePage | JSONResponse:
        found = await caller(http)
        if isinstance(found, JSONResponse):
            return found
        reader, who = found
        try:
            rows = await reader.collections(who)
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return _unavailable()
        return KnowledgePage(items=[_collection(row, who) for row in rows])

    @router.get(
        DETAIL_PATH,
        operation_id="getKnowledge",
        response_model=KnowledgeCollection,
        response_model_exclude_none=True,
    )
    async def get_knowledge(http: Request, id: str) -> KnowledgeCollection | JSONResponse:
        found = await caller(http)
        if isinstance(found, JSONResponse):
            return found
        reader, who = found
        collection_id = _parsed(id)
        if collection_id is None:
            return _not_found()
        try:
            row = await reader.collection(who, collection_id)
            docs = None if row is None else await reader.documents(who, collection_id)
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return _unavailable()
        if row is None or docs is None:
            return _not_found()
        return _collection(row, who, docs)

    @router.get(
        DOCS_PATH,
        operation_id="listKnowledgeDocs",
        response_model=KnowledgeDocPage,
        response_model_exclude_none=True,
    )
    async def list_knowledge_docs(http: Request, id: str) -> KnowledgeDocPage | JSONResponse:
        found = await caller(http)
        if isinstance(found, JSONResponse):
            return found
        reader, who = found
        collection_id = _parsed(id)
        if collection_id is None:
            return _not_found()
        try:
            docs = await reader.documents(who, collection_id)
        except ConnectionError:
            _log.warning("api.knowledge.unavailable")
            return _unavailable()
        return _not_found() if docs is None else KnowledgeDocPage(items=[_doc(d) for d in docs])

    return router


def _parsed(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


__all__ = [
    "SENSITIVITY",
    "KnowledgeCollection",
    "KnowledgeDoc",
    "KnowledgeDocPage",
    "KnowledgePage",
    "KnowledgeSource",
    "UserRef",
    "build_router",
]
