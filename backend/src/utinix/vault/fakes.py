"""In-memory fakes for Vault's ports, with the same semantics as the Postgres adapter.

Unit tests in other layers use these. Behaviour that differs from production is a bug here.

Owner: Vault (Indra).
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal
from uuid import UUID

from utinix.vault.ports import (
    RRF_K,
    AuditEvent,
    GatewayRequestRow,
    NewChunk,
    RetrievalScope,
    RetrievedChunk,
    ToolCall,
    require_aware,
    validate_new_chunks,
)

Status = Literal["draft", "effective", "superseded", "withdrawn"]


@dataclass(frozen=True, slots=True)
class FakeChunk:
    chunk_id: UUID
    org_id: UUID
    document_version_id: UUID
    content: str
    embedding: tuple[float, ...]
    audience: frozenset[str]
    status: Status
    valid_from: datetime
    valid_to: datetime | None = None  # None = open-ended, like '[from,)'
    clause_id: UUID | None = None

    def visible(self, scope: RetrievalScope, as_of: datetime) -> bool:
        in_force = self.valid_from <= as_of and (self.valid_to is None or as_of < self.valid_to)
        return (
            self.org_id == scope.org_id
            and bool(self.audience & scope.groups)
            and self.status == "effective"
            and in_force
        )


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


def _terms(text: str) -> set[str]:
    return {word for word in text.lower().split() if word}


@dataclass
class FakeRetrieval:
    """Implements `RetrievalPort`. Set `broken = True` to simulate a storage error."""

    chunks: list[FakeChunk] = field(default_factory=lambda: [])
    broken: bool = False

    async def retrieve(
        self,
        scope: RetrievalScope,
        text: str,
        dense: Sequence[float],
        as_of: datetime,
        k: int = 20,
    ) -> list[RetrievedChunk]:
        require_aware(as_of)
        if self.broken or not scope.groups:
            return []
        allowed = [c for c in self.chunks if c.visible(scope, as_of)]  # filter before both legs

        query = _terms(text)
        lexical = sorted(
            (c for c in allowed if query & _terms(c.content)),
            key=lambda c: -len(query & _terms(c.content)),
        )
        semantic = sorted(allowed, key=lambda c: -_cosine(dense, c.embedding))

        fused: dict[UUID, float] = {}
        for ranking in (lexical, semantic):
            for rank, chunk in enumerate(ranking, start=1):
                fused[chunk.chunk_id] = fused.get(chunk.chunk_id, 0.0) + 1.0 / (RRF_K + rank)

        by_id = {c.chunk_id: c for c in allowed}
        top = sorted(fused.items(), key=lambda item: -item[1])[:k]
        return [
            RetrievedChunk(
                chunk_id=chunk_id,
                document_version_id=by_id[chunk_id].document_version_id,
                clause_id=by_id[chunk_id].clause_id,
                content=by_id[chunk_id].content,
                score=score,
            )
            for chunk_id, score in top
        ]


@dataclass
class FakeChunkRepository:
    """`ChunkRepository` over a `FakeRetrieval`, with the same supersession rules."""

    retrieval: FakeRetrieval
    documents: dict[UUID, UUID] = field(default_factory=lambda: {})  # document id -> org id
    _current: dict[UUID, tuple[UUID, datetime]] = field(default_factory=lambda: {})

    async def publish_version(
        self,
        org_id: UUID,
        document_id: UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
    ) -> UUID:
        validate_new_chunks(chunks, effective_from)
        if self.documents.get(document_id) != org_id:
            raise LookupError("document not found for this org")
        current = self._current.get(document_id)
        if current is not None:
            old_version, starts = current
            if effective_from <= starts:
                raise ValueError("effective_from must be after the current version starts")
            self.retrieval.chunks = [
                replace(c, valid_to=effective_from)
                if c.document_version_id == old_version and c.valid_to is None
                else c
                for c in self.retrieval.chunks
            ]
        version = uuid.uuid4()
        self.retrieval.chunks += [
            FakeChunk(
                chunk_id=uuid.uuid4(),
                org_id=org_id,
                document_version_id=version,
                content=c.content,
                embedding=tuple(c.embedding),
                audience=c.audience,
                status="effective",
                valid_from=effective_from,
            )
            for c in chunks
        ]
        self._current[document_id] = (version, effective_from)
        return version


@dataclass
class FakeGatewayRequestRepository:
    """Implements `GatewayRequestRepository`. Set `broken = True` to simulate a storage error."""

    rows: list[GatewayRequestRow] = field(default_factory=list[GatewayRequestRow])
    broken: bool = False

    async def write(self, record: GatewayRequestRow) -> None:
        require_aware(record.started_at)
        if self.broken:
            raise ConnectionError("request log store down")
        if any(
            r.request_id == record.request_id and r.started_at == record.started_at
            for r in self.rows
        ):
            raise ValueError("duplicate request log row")  # the table's primary key
        self.rows.append(record)


@dataclass
class FakeAuditRepository:
    """Implements `AuditRepository`. Validation lives in `AuditEvent` and `ToolCall`, so the
    fake rejects exactly what the adapter rejects before reaching the database."""

    events: list[AuditEvent] = field(default_factory=list[AuditEvent])
    tool_calls: list[ToolCall] = field(default_factory=list[ToolCall])
    broken: bool = False

    async def record(self, event: AuditEvent) -> None:
        if self.broken:
            raise ConnectionError("audit store down")
        self.events.append(event)

    async def record_tool_call(self, call: ToolCall) -> None:
        if self.broken:
            raise ConnectionError("audit store down")
        self.tool_calls.append(call)
