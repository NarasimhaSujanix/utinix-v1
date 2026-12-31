"""In-memory fakes for Vault's ports, with the same semantics as the Postgres adapter.

Unit tests in other layers use these. Behaviour that differs from production is a bug here.

Owner: Vault (Indra).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Final, Literal, cast
from uuid import UUID, uuid4

from utinix.contracts.text import MaskedText
from utinix.vault.ports import (
    AUDIT_COUNT_CAP,
    CHAT_FILE_SEARCH_MAX,
    COLLECTION_DOCUMENTS_MAX,
    COLLECTION_READERS,
    COLLECTION_WRITERS,
    CONNECTOR_SLUG,
    DECIDERS,
    DEFAULT_QUOTA_BYTES,
    HELD_READERS,
    KNOWLEDGE_DOCUMENTS_MAX,
    LINK_SECONDS_MAX,
    MIME,
    POLICY_ADMINS,
    READING_OWNERS,
    REPLAY_WINDOW,
    RRF_K,
    SCAN_ENGINE,
    SCAN_TIMEOUT,
    SHA256,
    SUGGESTION_REJECTED_SHOWN,
    SUGGESTIONS_SHOWN_MAX,
    SUGGESTIONS_WAITING_MAX,
    TOOL_KEY,
    TRASH_DAYS,
    AppliedPolicyChange,
    ArtifactPage,
    ArtifactVersion,
    AssistantReply,
    AttachmentStatus,
    AuditEvent,
    AuditPage,
    AuditQuery,
    AuditRecord,
    BlockedFileError,
    BlockReason,
    BufferedEvent,
    Caller,
    ChainPosition,
    ChatFileChunk,
    ChatFileHit,
    ChatFileOutline,
    ChatSummary,
    ClaimedChatFile,
    ClaimLostError,
    CleanBucket,
    CollectionDetailRow,
    CollectionDocumentRow,
    CollectionIntake,
    CollectionNameTakenError,
    CollectionReading,
    CollectionRef,
    CollectionSettings,
    CollectionSummary,
    ConnectionInfo,
    ConnectionTokens,
    ConnectorKind,
    DepartmentInfo,
    DirectoryMatch,
    DocumentReading,
    FeedbackReview,
    FeedbackTotals,
    FileAccess,
    FileEntry,
    FileExistsInFolderError,
    FileNotReadyError,
    FileShare,
    GatewayRequestEntry,
    GatewayRequestGroup,
    GatewayRequestGroupBy,
    GatewayRequestQuery,
    GatewayRequestRow,
    GroupInfo,
    HeldFinding,
    IdempotencyKeyReusedError,
    IngestionJobRow,
    IngestionStatus,
    InvalidOwnerError,
    JobCompletion,
    JobHold,
    MessageRef,
    ModelCallRow,
    NewArtifact,
    NewAttachment,
    NewChunk,
    NewCollection,
    NewIngestionJob,
    NewSuggestion,
    OAuthTokens,
    ObjectOwner,
    ObjectUsage,
    OwnerInfo,
    PendingObject,
    PersonalToolPolicy,
    PolicyChange,
    PolicyChangeStale,
    PolicyVersion,
    PrivacyClass,
    PublishedDocument,
    QuotaExceededError,
    ReadableCollection,
    Reading,
    ReadState,
    Requester,
    RereadOutcome,
    RetrievalScope,
    RetrievedChunk,
    ReviewOutcome,
    ScannerUnavailableError,
    ScanPending,
    ScanResult,
    ScanState,
    ScanVerdict,
    SessionRecord,
    ShareView,
    ShieldDecisionRow,
    ShieldLogRow,
    SiemState,
    SignIn,
    SpaceUsage,
    StaffName,
    StoredArtifact,
    StoredAttachment,
    StoredMessage,
    Suggestion,
    SuggestionOutcome,
    ToolCall,
    ToolPolicy,
    TooManySuggestionsError,
    UnknownDepartmentError,
    UnknownGroupsError,
    Upload,
    UploadedFile,
    UsageGroup,
    UsageGroupBy,
    UsageTotals,
    UserSpaceUsage,
    VersionChangedError,
    WorkflowStep,
    WorkflowStepType,
    check_chat_file_chunks,
    check_decision_rows,
    check_event,
    check_job_hold,
    check_new_artifact,
    check_new_attachment,
    check_new_collection,
    check_new_job,
    check_policy_change,
    check_step,
    policy_change_body,
    require_aware,
    require_masked,
    validate_new_chunks,
    validate_window,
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
    page_start: int | None = None
    page_end: int | None = None
    breadcrumb: tuple[str, ...] = ()
    bboxes: tuple[tuple[float, float, float, float, float], ...] = ()
    document_id: UUID | None = None  # with `title`, what search_chunks returns since 0029
    title: str | None = None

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
                page_start=by_id[chunk_id].page_start,
                page_end=by_id[chunk_id].page_end,
                breadcrumb=by_id[chunk_id].breadcrumb,
                document_id=by_id[chunk_id].document_id,
                title=by_id[chunk_id].title,
            )
            for chunk_id, score in top
        ]


@dataclass
class FakeChunkRepository:
    """`ChunkRepository` over a `FakeRetrieval`, with the same supersession rules."""

    retrieval: FakeRetrieval
    documents: dict[UUID, UUID] = field(default_factory=lambda: {})  # document id -> org id
    _current: dict[UUID, tuple[UUID, datetime, datetime | None]] = field(default_factory=lambda: {})
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)  # what `current_version` calls now
    version_sha256: dict[UUID, str | None] = field(default_factory=lambda: {})
    version_document: dict[UUID, UUID] = field(default_factory=lambda: {})
    retitled: dict[UUID, str] = field(default_factory=lambda: {})  # by a re-read
    queue: FakeIngestionQueue | None = None  # finishes a job with the publish, as the SQL does
    # Held documents (migration 0022): a draft's period, every version in the order it was
    # written (the SQL's version_no), and which of them are or were in force.
    drafts: dict[UUID, tuple[datetime, datetime | None]] = field(default_factory=lambda: {})
    in_force: set[UUID] = field(default_factory=set[UUID])
    withdrawn: set[UUID] = field(default_factory=set[UUID])
    _written: dict[UUID, list[UUID]] = field(default_factory=lambda: {})

    def current_version(self, document_id: UUID) -> UUID | None:
        current = self._current.get(document_id)
        if current is None:
            return None
        ends = current[2]
        return current[0] if ends is None or ends > self.clock() else None

    def version_with_content(self, document_id: UUID, sha256: str | None) -> UUID | None:
        """The earliest published version of this text (None: any) whose period is not over."""
        for version in self._written.get(document_id, []):
            same = sha256 is None or self.version_sha256.get(version) == sha256
            if same and self._period(version) is not None:
                return version
        return None

    def still_published(self, version: UUID) -> bool:
        """Whether this version is published and its period is not over."""
        return self._period(version) is not None

    def version_no(self, version: UUID) -> int:
        """1 for the first version written of its document, as the SQL numbers them."""
        return self._written[self.version_document[version]].index(version) + 1

    def _period(self, version: UUID) -> tuple[datetime, datetime | None] | None:
        """A published version's start and end, from its chunks; None once it is over."""
        for c in self.retrieval.chunks:
            if c.document_version_id == version and c.status == "effective":
                over = c.valid_to is not None and c.valid_to <= self.clock()
                return None if over else (c.valid_from, c.valid_to)
        return None

    async def publish_version(  # noqa: PLR0913 - keyword-only options after the version
        self,
        org_id: UUID,
        document_id: UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
        *,
        sha256: str | None = None,
        effective_to: datetime | None = None,
        complete: JobCompletion | None = None,
    ) -> UUID:
        validate_new_chunks(chunks, effective_from)
        validate_window(effective_from, effective_to)
        if sha256 is not None and not SHA256.fullmatch(sha256):
            raise ValueError("sha256 must be a hex digest")
        if self.documents.get(document_id) != org_id:
            raise LookupError("document not found for this org")
        if complete is not None:
            if self.queue is None:
                raise TypeError("a completion needs the fake to be given its queue")
            if not await self.queue.heartbeat(complete.job_id, complete.worker):
                raise ClaimLostError("the job is no longer held by this worker")
        self._close_current(document_id, effective_from)
        version = self._write(
            org_id, document_id, chunks, status="effective", start=effective_from, end=effective_to
        )
        self._current[document_id] = (version, effective_from, effective_to)
        self.in_force.add(version)
        self.version_sha256[version] = sha256
        if complete is not None and self.queue is not None:
            await self.queue.complete(
                complete.job_id,
                complete.worker,
                chunk_count=complete.chunk_count,
                document_id=document_id,
                version_id=version,
            )
        return version

    async def replace_chunks(  # noqa: PLR0913 - keyword-only options after the chunks
        self,
        org_id: UUID,
        version_id: UUID,
        chunks: Sequence[NewChunk],
        *,
        sha256: str,
        complete: JobCompletion,
        reread: bool = False,
        title: str | None = None,
    ) -> None:
        document_id, period = self.version_document.get(version_id), self._period(version_id)
        if (
            document_id is None
            or period is None
            or self.documents.get(document_id) != org_id
            or not (reread or self.version_sha256.get(version_id) == sha256)
        ):
            raise VersionChangedError("the version has ended or holds another text")
        start, end = period
        validate_new_chunks(chunks, start)
        if self.queue is None:
            raise TypeError("a completion needs the fake to be given its queue")
        if not await self.queue.complete(
            complete.job_id,
            complete.worker,
            chunk_count=complete.chunk_count,
            document_id=document_id,
            version_id=version_id,
        ):
            raise ClaimLostError("the job is no longer held by this worker")
        self.version_sha256[version_id] = sha256
        if title is not None:
            self.retitled[document_id] = title
        self.retrieval.chunks = [
            replace(c, status="superseded")
            if c.document_version_id == version_id and c.status == "effective"
            else c
            for c in self.retrieval.chunks
        ]
        self._write_chunks(org_id, version_id, chunks, status="effective", start=start, end=end)

    def _close_current(self, document_id: UUID, at: datetime) -> None:
        """End the version in force at `at`; refuse a start that is not after its own."""
        current = self._current.get(document_id)
        if current is None:
            return
        old_version, starts, _ = current
        if at <= starts:
            raise ValueError("effective_from must be after the current version starts")
        self.retrieval.chunks = [
            replace(c, valid_to=at)
            if c.document_version_id == old_version
            and c.status == "effective"
            and (c.valid_to is None or c.valid_to > at)
            else c
            for c in self.retrieval.chunks
        ]

    def _write(  # noqa: PLR0913 - one version: whose, what, its status and its period
        self,
        org_id: UUID,
        document_id: UUID,
        chunks: Sequence[NewChunk],
        *,
        status: Status,
        start: datetime,
        end: datetime | None,
    ) -> UUID:
        version = uuid.uuid4()
        self.version_document[version] = document_id  # before the chunks, which name it
        self._write_chunks(org_id, version, chunks, status=status, start=start, end=end)
        self._written.setdefault(document_id, []).append(version)
        return version

    def _write_chunks(  # noqa: PLR0913 - one version: whose, which, its status and its period
        self,
        org_id: UUID,
        version: UUID,
        chunks: Sequence[NewChunk],
        *,
        status: Status,
        start: datetime,
        end: datetime | None,
    ) -> None:
        self.retrieval.chunks += [
            FakeChunk(
                chunk_id=uuid.uuid4(),
                org_id=org_id,
                document_version_id=version,
                document_id=self.version_document.get(version),
                content=c.content,
                embedding=tuple(c.embedding),
                audience=c.audience,
                status=status,
                valid_from=start,
                page_start=c.page_start,
                page_end=c.page_end,
                breadcrumb=c.breadcrumb,
                bboxes=c.bboxes,
                valid_to=end,
            )
            for c in chunks
        ]

    async def hold_version(  # noqa: PLR0913 - mirrors the port
        self,
        org_id: UUID,
        document_id: UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
        *,
        hold: JobHold,
        sha256: str | None = None,
        effective_to: datetime | None = None,
    ) -> UUID:
        """`HeldVersions`: the same write as a draft, which `FakeChunk.visible` never shows."""
        validate_new_chunks(chunks, effective_from)
        validate_window(effective_from, effective_to)
        if sha256 is not None and not SHA256.fullmatch(sha256):
            raise ValueError("sha256 must be a hex digest")
        check_job_hold(hold)
        if self.queue is None:
            raise TypeError("a hold needs the fake to be given its queue")
        if not await self.queue.heartbeat(hold.job_id, hold.worker):
            raise ClaimLostError("the job is no longer held by this worker")
        if self.documents.get(document_id) != org_id:
            raise LookupError("document not found for this org")
        current = self._current.get(document_id)
        if current is not None and effective_from <= current[1]:
            raise ValueError("effective_from must be after the current version starts")
        version = self._write(
            org_id, document_id, chunks, status="draft", start=effective_from, end=effective_to
        )
        self.drafts[version] = (effective_from, effective_to)
        self.version_sha256[version] = sha256
        self.queue.hold(
            hold.job_id,
            hold.worker,
            chunk_count=hold.chunk_count,
            document_id=document_id,
            version_id=version,
            findings=tuple(hold.findings),
            personal_data=hold.personal_data,
        )
        return version

    def accept_draft(self, version: UUID, *, at: datetime | None) -> ReviewOutcome:
        """The version half of `accept_held_ingestion`. `at` is the acceptance instant for a
        job that requested no date; None keeps the start the draft was written with."""
        document_id = self.version_document[version]
        start, end = self.drafts[version]
        written = self._written[document_id]
        if any(later in self.in_force for later in written[written.index(version) + 1 :]):
            return "version_superseded"
        if at is not None:
            start = at
        if end is not None and end <= start:
            return "window_ended"
        try:
            self._close_current(document_id, start)
        except ValueError:
            return "version_superseded"
        self.retrieval.chunks = [
            replace(c, status="effective", valid_from=start, valid_to=end)
            if c.document_version_id == version and c.status == "draft"
            else c
            for c in self.retrieval.chunks
        ]
        del self.drafts[version]
        self.in_force.add(version)
        self._current[document_id] = (version, start, end)
        return "accepted"

    def discard_draft(self, version: UUID) -> None:
        """The version half of `reject_held_ingestion`: the chunks go, a tombstone stays."""
        self.retrieval.chunks = [
            c
            for c in self.retrieval.chunks
            if not (c.document_version_id == version and c.status == "draft")
        ]
        del self.drafts[version]
        self.withdrawn.add(version)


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


# The roles migration 0010's read policy lets see the request log.
_GATEWAY_LOG_READERS: Final = frozenset({"platform_admin", "budget_owner", "auditor"})
_INDIA: Final = timedelta(hours=5, minutes=30)


def _percentile(values: list[int], fraction: float) -> int | None:
    """Postgres's `percentile_disc`: the first value whose position reaches the fraction."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def _group_key(row: GatewayRequestRow, by: GatewayRequestGroupBy) -> str | None:
    if by in {"day", "hour"}:
        local = row.started_at.astimezone(UTC) + _INDIA
        return local.strftime("%Y-%m-%d" if by == "day" else "%Y-%m-%dT%H")
    return cast("str | None", getattr(row, by))


def _entry(r: GatewayRequestRow) -> GatewayRequestEntry:
    return GatewayRequestEntry(
        request_id=r.request_id,
        started_at=r.started_at,
        route=r.route,
        alias=r.alias,
        model=r.model,
        user_hmac=r.user_hmac,
        department=r.department,
        reserved_tokens=r.reserved_tokens,
        prompt_tokens=r.prompt_tokens,
        completion_tokens=r.completion_tokens,
        latency_ms=r.latency_ms,
        first_token_ms=r.first_token_ms,
        outcome=r.outcome,
    )


@dataclass
class FakeGatewayRequestReader:
    """Implements `GatewayRequestReader` over a `FakeGatewayRequestRepository`'s rows, with the
    same visibility as the table's row-level security. Set `broken = True` for an outage."""

    log: FakeGatewayRequestRepository
    broken: bool = False

    def _visible(self, caller: Caller) -> list[GatewayRequestRow]:
        if self.broken:
            raise ConnectionError("request log store down")
        return list(self.log.rows) if caller.roles & _GATEWAY_LOG_READERS else []

    async def page(self, caller: Caller, query: GatewayRequestQuery) -> list[GatewayRequestEntry]:
        rows = [
            r
            for r in self._visible(caller)
            if query.since <= r.started_at < query.until
            and query.alias in (None, r.alias)
            and query.outcome in (None, r.outcome)
            and query.department in (None, r.department)
            and (query.after is None or (r.started_at, r.request_id) < query.after)
        ]
        rows.sort(key=lambda r: (r.started_at, r.request_id), reverse=True)
        return [_entry(r) for r in rows[: query.limit]]

    async def one(self, caller: Caller, request_id: uuid.UUID) -> GatewayRequestEntry | None:
        return next((_entry(r) for r in self._visible(caller) if r.request_id == request_id), None)

    async def totals(
        self, caller: Caller, since: datetime, until: datetime, by: GatewayRequestGroupBy
    ) -> list[GatewayRequestGroup]:
        require_aware(since)
        require_aware(until)
        groups: dict[tuple[str | None, str], list[GatewayRequestRow]] = {}
        for r in self._visible(caller):
            if since <= r.started_at < until:
                groups.setdefault((_group_key(r, by), r.alias), []).append(r)
        ordered = sorted(
            groups.items(), key=lambda kv: (kv[0][0] is None, kv[0][0] or "", kv[0][1])
        )
        return [
            GatewayRequestGroup(
                key=key,
                alias=alias,
                requests=len(rows),
                prompt_tokens=sum(r.prompt_tokens for r in rows),
                completion_tokens=sum(r.completion_tokens for r in rows),
                p50_latency_ms=_percentile([r.latency_ms for r in rows], 0.5),
                p95_latency_ms=_percentile([r.latency_ms for r in rows], 0.95),
                p95_first_token_ms=_percentile(
                    [r.first_token_ms for r in rows if r.first_token_ms is not None], 0.95
                ),
                last_started_at=max(r.started_at for r in rows),
            )
            for (key, alias), rows in ordered
        ]


@dataclass
class FakeShieldDecisionRepository:
    """Implements `ShieldDecisionRepository`. Set `broken = True` to simulate a storage error.

    Rejects what the adapter rejects before a query (naive time, non-uuid request id) and keeps
    a call's rows together, like the adapter's one transaction."""

    rows: list[ShieldLogRow] = field(default_factory=list[ShieldLogRow])
    broken: bool = False

    async def write(self, rows: Sequence[ShieldLogRow]) -> None:
        check_decision_rows(rows)
        if self.broken:
            raise ConnectionError("decision log store down")
        self.rows.extend(rows)


@dataclass
class FakePolicyValueReader:
    """Implements `PolicyValueReader` for one org: `values` maps `(key, scope)` to the stored
    JSON value, as an applied ChangeRequest would leave it. Read only, like the real table for
    `utinix_api`. Set `broken = True` to simulate a database outage."""

    values: dict[tuple[str, str], object] = field(default_factory=dict[tuple[str, str], object])
    broken: bool = False
    calls: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def read(self, key: str, scope: str) -> object | None:
        self.calls.append((key, scope))
        if self.broken:
            raise ConnectionError("database unavailable")
        return self.values.get((key, scope))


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


@dataclass
class FakeAuditFeed:
    """Implements `AuditFeed` over a list of records; the cursor only moves forward, like the
    database's trigger. `broken` makes every call raise, as a lost database connection does.
    `heads` sets a chain head beyond the records kept, and `removed` the last seq retention
    dropped, as `chain_head` and `chain_anchor` do."""

    records: list[AuditRecord] = field(default_factory=list[AuditRecord])
    heads: dict[UUID, int] = field(default_factory=dict[UUID, int])
    removed: dict[UUID, int] = field(default_factory=dict[UUID, int])
    sent: dict[UUID, int] = field(default_factory=dict[UUID, int])
    failures: list[tuple[UUID, str]] = field(default_factory=list[tuple[UUID, str]])
    broken: bool = False

    def _check(self) -> None:
        if self.broken:
            raise ConnectionError("audit store down")

    async def positions(self) -> Sequence[ChainPosition]:
        self._check()
        heads = dict(self.heads)
        for r in self.records:
            heads[r.org_id] = max(heads.get(r.org_id, 0), r.seq)
        for org in heads:
            self.sent[org] = max(self.sent.get(org, 0), self.removed.get(org, 0))
        return [ChainPosition(o, h, self.sent[o]) for o, h in sorted(heads.items())]

    async def read_after(self, org_id: UUID, seq: int, limit: int) -> Sequence[AuditRecord]:
        self._check()
        rows = sorted((r for r in self.records if r.org_id == org_id and r.seq > seq),
                      key=lambda r: r.seq)  # fmt: skip
        return rows[:limit]

    async def acknowledge(self, org_id: UUID, seq: int) -> None:
        self._check()
        if seq < self.sent.get(org_id, 0):
            raise ValueError("siem cursor only moves forward")
        self.sent[org_id] = seq

    async def note_failure(self, org_id: UUID, code: str) -> None:
        self._check()
        self.failures.append((org_id, code))


@dataclass
class FakeAuditReader:
    """Implements `AuditReader` over a list of records, with the adapter's filters and order."""

    records: list[AuditRecord] = field(default_factory=list[AuditRecord])
    siem: dict[UUID, SiemState] = field(default_factory=dict[UUID, SiemState])
    broken: bool = False
    queries: list[AuditQuery] = field(default_factory=list[AuditQuery])

    def _match(self, r: AuditRecord, q: AuditQuery, *, paged: bool) -> bool:
        if r.org_id != q.org_id or r.at < q.since:
            return False
        if paged and q.before_seq is not None and r.seq >= q.before_seq:
            return False
        if q.text is None:
            return True
        needle = q.text.lower()
        fields = (r.action, r.object_type, r.object_id or "")
        return any(needle in f.lower() for f in fields) or r.actor_hmac in q.actors

    async def page(self, query: AuditQuery) -> AuditPage:
        if self.broken:
            raise ConnectionError("audit store down")
        self.queries.append(query)
        rows = sorted((r for r in self.records if self._match(r, query, paged=True)),
                      key=lambda r: -r.seq)  # fmt: skip
        total = sum(1 for r in self.records if self._match(r, query, paged=False))
        return AuditPage(rows[: query.limit], min(total, AUDIT_COUNT_CAP), total > AUDIT_COUNT_CAP)

    async def siem_state(self, org_id: UUID) -> SiemState:
        if self.broken:
            raise ConnectionError("audit store down")
        return self.siem.get(org_id, SiemState(0, 0, None, None, None))

    async def for_request(self, org_id: UUID, request_id: UUID) -> Sequence[AuditRecord]:
        if self.broken:
            raise ConnectionError("audit store down")
        return sorted(
            (r for r in self.records if r.org_id == org_id
             and (r.request_id == request_id or r.object_id == str(request_id))),
            key=lambda r: r.seq,
        )  # fmt: skip


# The roles each table's RLS policy lets read (migration 0010).
_CALL_READERS = frozenset({"platform_admin", "budget_owner", "auditor"})
_SHIELD_READERS = frozenset({"security_admin", "auditor"})


@dataclass
class FakeTraceStore:
    """Implements `TraceStore`; like RLS, a caller without a reading role sees no rows."""

    # Rows with no message id, by org: (user_hmac, row).
    calls: dict[UUID, list[tuple[str, ModelCallRow]]] = field(
        default_factory=dict[UUID, list[tuple[str, ModelCallRow]]]
    )
    # Rows that carry a message id, by (org, message).
    message_calls: dict[tuple[UUID, UUID], list[ModelCallRow]] = field(
        default_factory=dict[tuple[UUID, UUID], list[ModelCallRow]]
    )
    decisions: dict[tuple[UUID, UUID], list[ShieldDecisionRow]] = field(
        default_factory=dict[tuple[UUID, UUID], list[ShieldDecisionRow]]
    )
    broken: bool = False

    async def calls_for_message(
        self, org_id: UUID, roles: frozenset[str], message_id: UUID
    ) -> Sequence[ModelCallRow]:
        if self.broken:
            raise ConnectionError("database down")
        if not roles & _CALL_READERS:
            return []
        rows = self.message_calls.get((org_id, message_id), [])
        return sorted(rows, key=lambda c: c.started_at)[:50]

    async def model_calls(
        self, org_id: UUID, roles: frozenset[str], user_hmac: str, start: datetime, end: datetime
    ) -> Sequence[ModelCallRow]:
        if self.broken:
            raise ConnectionError("database down")
        if not roles & _CALL_READERS:
            return []
        rows = [c for u, c in self.calls.get(org_id, []) if u == user_hmac]
        return sorted((c for c in rows if start <= c.started_at <= end),
                      key=lambda c: c.started_at)[:50]  # fmt: skip

    async def shield_decisions(
        self, org_id: UUID, roles: frozenset[str], message_id: UUID
    ) -> Sequence[ShieldDecisionRow]:
        if self.broken:
            raise ConnectionError("database down")
        if not roles & _SHIELD_READERS:
            return []
        return sorted(self.decisions.get((org_id, message_id), []), key=lambda d: d.at)[:100]


@dataclass
class FakeStaffDirectory:
    people: dict[UUID, list[StaffName]] = field(default_factory=dict[UUID, list[StaffName]])
    calls: int = 0

    async def names(self, org_id: UUID) -> Sequence[StaffName]:
        self.calls += 1
        return list(self.people.get(org_id, []))


@dataclass
class _FakeChat:
    owner: Requester
    title: MaskedText | None
    pinned: bool = False
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    deleted: bool = False
    messages: list[StoredMessage] = field(default_factory=list[StoredMessage])


@dataclass
class FakeConversations:
    """Implements `ChatRepository` and `MessageRepository` in memory, with the adapter's rules:
    only `MaskedText`, a user sees only their own chats, refusals need a reason."""

    chats: dict[UUID, _FakeChat] = field(default_factory=dict[UUID, _FakeChat])
    ratings: dict[tuple[UUID, UUID], str] = field(default_factory=dict[tuple[UUID, UUID], str])
    reply_requests: dict[UUID, UUID] = field(default_factory=dict[UUID, UUID])  # run id -> row id

    def require_chat(self, who: Requester, chat_id: UUID) -> None:
        """Raise ``LookupError`` unless ``who`` can see ``chat_id`` (the RLS owner check)."""
        self._chat(who, chat_id)

    def _chat(self, who: Requester, chat_id: UUID) -> _FakeChat:
        chat = self.chats.get(chat_id)
        if chat is None or chat.owner != who or chat.deleted:
            raise LookupError("chat not found for this user")
        return chat

    async def create(self, who: Requester, title: MaskedText | None = None) -> UUID:
        if title is not None:
            require_masked(title, "chat title")
        chat_id = uuid.uuid4()
        self.chats[chat_id] = _FakeChat(who, title)
        return chat_id

    async def get(self, who: Requester, chat_id: UUID) -> ChatSummary | None:
        try:
            c = self._chat(who, chat_id)
        except LookupError:
            return None
        return ChatSummary(chat_id, c.title, c.pinned, c.updated_at)

    async def recent(self, who: Requester, limit: int = 50) -> list[ChatSummary]:
        mine = [(i, c) for i, c in self.chats.items() if c.owner == who and not c.deleted]
        mine.sort(key=lambda ic: (ic[1].pinned, ic[1].updated_at), reverse=True)
        return [ChatSummary(i, c.title, c.pinned, c.updated_at) for i, c in mine[:limit]]

    async def rename(self, who: Requester, chat_id: UUID, title: MaskedText) -> bool:
        require_masked(title, "chat title")
        return self._set(who, chat_id, title=title)

    async def drop_title(self, who: Requester, chat_id: UUID, title: MaskedText) -> bool:
        require_masked(title, "chat title")
        found = await self.get(who, chat_id)
        if found is None or found.title != title:
            return False
        return self._set(who, chat_id, title=None)

    async def pin(self, who: Requester, chat_id: UUID, pinned: bool) -> bool:
        return self._set(who, chat_id, pinned=pinned)

    async def delete(self, who: Requester, chat_id: UUID) -> bool:
        return self._set(who, chat_id, deleted=True)

    def _set(self, who: Requester, chat_id: UUID, **changes: object) -> bool:
        try:
            chat = self._chat(who, chat_id)
        except LookupError:
            return False
        for name, value in changes.items():
            setattr(chat, name, value)
        return True

    async def add_user_message(
        self, who: Requester, chat_id: UUID, text: MaskedText, request_id: UUID | None = None
    ) -> MessageRef:
        require_masked(text, "message text")
        return self._append(who, chat_id, StoredMessage(self._ref(), "user", text, None, None, ()))

    async def add_reply(
        self, who: Requester, chat_id: UUID, reply: AssistantReply, request_id: UUID | None = None
    ) -> MessageRef:
        stored = StoredMessage(self._ref(), "assistant", reply.text, reply.status,
                               reply.refusal_reason, tuple(reply.citations),
                               reply.question_flagged)  # fmt: skip
        if request_id is not None:
            self.reply_requests[request_id] = stored.ref.id  # the run id the stream carried
        return self._append(who, chat_id, stored)

    async def history(self, who: Requester, chat_id: UUID, limit: int = 200) -> list[StoredMessage]:
        try:
            return self._chat(who, chat_id).messages[:limit]
        except LookupError:
            return []

    async def find(self, who: Requester, message_id: UUID) -> StoredMessage | None:
        """Resolve a bare message id to its `StoredMessage`, scoped to the caller's chats.

        Mirrors RLS: a message in another user's chat behaves as missing, so the route can
        answer 404 without leaking whether the id exists.
        """
        row_id = self.reply_requests.get(message_id, message_id)  # a reply's run id, as Vault
        for chat in self.chats.values():
            if chat.owner != who:
                continue
            for message in chat.messages:
                if message.ref.id in (message_id, row_id):
                    return message
        return None

    async def rate(
        self,
        who: Requester,
        message: MessageRef,
        rating: Literal["up", "down"],
        reason: str | None = None,
        comment: MaskedText | None = None,
    ) -> None:
        if comment is not None:
            require_masked(comment, "feedback comment")
        if reason is not None and not re.match(r"^[a-z][a-z_]{0,39}$", reason):
            raise ValueError("feedback reason must be a code from the fixed list")  # as Vault does
        mine = (m.ref for c in self.chats.values() if c.owner == who for m in c.messages)
        if message not in mine:
            raise LookupError("message not found for this user")
        self.ratings[(message.id, who.user_id)] = rating

    @staticmethod
    def _ref() -> MessageRef:
        return MessageRef(uuid.uuid4(), datetime.now(UTC))

    def _append(self, who: Requester, chat_id: UUID, message: StoredMessage) -> MessageRef:
        chat = self._chat(who, chat_id)
        chat.messages.append(message)
        chat.updated_at = message.ref.created_at
        return message.ref


@dataclass
class _ShareRow:
    """One share. Kept exactly as the Postgres row would be: hash, not token."""

    chat_id: UUID
    token_hash: bytes
    created_by: UUID
    owner_org_id: UUID
    created_at: datetime
    expires_at: datetime | None
    revoked_at: datetime | None = None


@dataclass
class FakeShareRepository:
    """`ShareRepository` in memory, with the adapter's rules (I-10, ADR 0025).

    Mirrors the Postgres adapter: owner check on `create` and `revoke`, hash-only storage,
    revoked and expired rows resolve to `None`. Needs a `FakeConversations` to answer the
    owner check the same way RLS will in production.
    """

    conversations: FakeConversations
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    rows: dict[bytes, _ShareRow] = field(default_factory=dict[bytes, _ShareRow])

    async def create(
        self,
        who: Requester,
        chat_id: UUID,
        *,
        expires_at: datetime | None = None,
    ) -> str:
        if expires_at is not None:
            require_aware(expires_at)
        try:
            self.conversations.require_chat(who, chat_id)
        except LookupError as exc:
            raise LookupError("chat not found for this user") from exc
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).digest()
        self.rows[token_hash] = _ShareRow(
            chat_id=chat_id,
            token_hash=token_hash,
            created_by=who.user_id,
            owner_org_id=who.org_id,
            created_at=self.clock(),
            expires_at=expires_at,
        )
        return token

    async def resolve(self, token: str) -> ShareView | None:
        token_hash = hashlib.sha256(token.encode("utf-8")).digest()
        row = self.rows.get(token_hash)
        if row is None or row.revoked_at is not None:
            return None
        if row.expires_at is not None and self.clock() >= row.expires_at:
            return None
        return ShareView(
            chat_id=row.chat_id,
            created_by=row.created_by,
            owner_org_id=row.owner_org_id,
            created_at=row.created_at,
        )

    async def revoke(self, who: Requester, chat_id: UUID) -> int:
        try:
            self.conversations.require_chat(who, chat_id)
        except LookupError:
            return 0
        now = self.clock()
        marked = 0
        for row in self.rows.values():
            if row.chat_id == chat_id and row.revoked_at is None:
                row.revoked_at = now
                marked += 1
        return marked


@dataclass
class _FakeAttachment:
    """One attachment row with the extra fields the fake needs to replay claim/finish."""

    row: StoredAttachment
    owner: Requester
    deleted: bool = False
    locked_by: str | None = None


@dataclass
class FakeAttachmentRepository:
    """`AttachmentRepository` in memory, with the Postgres adapter's rules:

    - owner-only reads and writes (I-5): a stranger sees `None`/`[]`/`False`;
    - idempotency per `(chat_id, sha256)`: the same bytes uploaded twice into one chat
      return the same row rather than creating a second one;
    - status transitions `pending → ingesting → ready | failed`, and `pending |
      ingesting → quarantined`; the fake also checks that only the worker that holds the
      row may advance it (step 2's Postgres advisory lock, modelled here with `locked_by`);
    - `delete` keeps a tombstone (`deleted=True`) so an in-flight worker's `mark_ready`
      cannot resurrect a chat the user removed.
    """

    attachments: dict[UUID, _FakeAttachment] = field(default_factory=dict[UUID, "_FakeAttachment"])
    on_removed: Callable[[UUID], None] | None = None  # 0027's trigger: drops the file's chunks

    async def create(self, who: Requester, new: NewAttachment) -> StoredAttachment:
        check_new_attachment(new)
        existing = self._find_live_by_sha(who, new.chat_id, new.sha256)
        if existing is not None:
            return existing.row
        # Owner check: a chat the user cannot see must not accept an attachment either.
        # The API resolves this before calling us; the fake mirrors the Postgres FOREIGN
        # KEY + RLS behaviour by raising `LookupError` for an unknown chat / owner combo.
        if not self._owns_chat(who, new.chat_id):
            raise LookupError("chat not found for this user")
        now = datetime.now(UTC)
        row = StoredAttachment(
            id=uuid.uuid4(),
            chat_id=new.chat_id,
            filename=new.filename,
            kind=new.kind,
            mime=new.mime,
            size_bytes=new.size_bytes,
            sha256=new.sha256,
            object_id=new.object_id,
            status="pending",
            chunk_count=None,
            error_code=None,
            created_at=now,
            updated_at=now,
        )
        self.attachments[row.id] = _FakeAttachment(row=row, owner=who)
        return row

    async def get(
        self, who: Requester, chat_id: UUID, attachment_id: UUID
    ) -> StoredAttachment | None:
        a = self.attachments.get(attachment_id)
        if a is None or a.owner != who or a.deleted or a.row.chat_id != chat_id:
            return None
        return a.row

    async def list_for_chat(self, who: Requester, chat_id: UUID) -> list[StoredAttachment]:
        mine = [
            a
            for a in self.attachments.values()
            if a.owner == who and not a.deleted and a.row.chat_id == chat_id
        ]
        mine.sort(key=lambda a: (a.row.created_at, a.row.id))
        return [a.row for a in mine]

    async def chat_total_bytes(self, who: Requester, chat_id: UUID) -> int:
        return sum(
            a.row.size_bytes
            for a in self.attachments.values()
            if a.owner == who and not a.deleted and a.row.chat_id == chat_id
        )

    async def mark_ingesting(self, worker: str, attachment_id: UUID) -> bool:
        return self._transition(
            attachment_id,
            worker,
            from_status={"pending"},
            to_status="ingesting",
            claim=True,
        )

    async def mark_ready(self, worker: str, attachment_id: UUID, *, chunk_count: int) -> bool:
        if chunk_count < 0:
            raise ValueError("chunk_count must be >= 0")
        return self._transition(
            attachment_id,
            worker,
            from_status={"ingesting"},
            to_status="ready",
            require_lock=True,
            chunk_count=chunk_count,
        )

    async def mark_failed(
        self, worker: str, attachment_id: UUID, *, error_code: str, detail: str | None = None
    ) -> bool:
        return self._transition(
            attachment_id,
            worker,
            from_status={"ingesting"},
            to_status="failed",
            require_lock=True,
            error_code=error_code,
        )

    async def mark_quarantined(
        self, worker: str, attachment_id: UUID, *, error_code: str, detail: str | None = None
    ) -> bool:
        return self._transition(
            attachment_id,
            worker,
            from_status={"pending", "ingesting"},
            to_status="quarantined",
            require_lock=False,
            error_code=error_code,
        )

    async def delete(self, who: Requester, chat_id: UUID, attachment_id: UUID) -> bool:
        a = self.attachments.get(attachment_id)
        if a is None or a.owner != who or a.deleted or a.row.chat_id != chat_id:
            return False
        a.deleted = True
        if self.on_removed is not None:
            self.on_removed(attachment_id)
        return True

    def _owns_chat(self, who: Requester, chat_id: UUID) -> bool:
        # The real adapter joins to `conversation.chat`; here we treat a never-seen chat as
        # owned so a single-port test does not have to wire `FakeConversations` too. A
        # cross-user attempt still fails because `_FakeAttachment.owner` is set to the
        # current caller and reads filter on it.
        existing = [a for a in self.attachments.values() if a.row.chat_id == chat_id]
        return not existing or any(a.owner == who for a in existing)

    def _find_live_by_sha(
        self, who: Requester, chat_id: UUID, sha256: str
    ) -> _FakeAttachment | None:
        for a in self.attachments.values():
            if (
                a.owner == who
                and not a.deleted
                and a.row.chat_id == chat_id
                and a.row.sha256 == sha256
            ):
                return a
        return None

    def _transition(  # noqa: PLR0913 - keyword-only transition parameters
        self,
        attachment_id: UUID,
        worker: str,
        *,
        from_status: set[AttachmentStatus],
        to_status: AttachmentStatus,
        claim: bool = False,
        require_lock: bool = False,
        chunk_count: int | None = None,
        error_code: str | None = None,
    ) -> bool:
        a = self.attachments.get(attachment_id)
        if a is None or a.deleted or a.row.status not in from_status:
            return False
        if require_lock and a.locked_by != worker:
            return False
        if claim:
            a.locked_by = worker
        a.row = replace(
            a.row,
            status=to_status,
            chunk_count=chunk_count if chunk_count is not None else a.row.chunk_count,
            error_code=error_code if error_code is not None else a.row.error_code,
            updated_at=datetime.now(UTC),
        )
        if to_status in {"ready", "failed", "quarantined"}:
            a.locked_by = None
        return True


@dataclass
class FakeChatFileStore:
    """`ChatFileStore` in memory, over a `FakeAttachmentRepository`, with migration 0027's
    rules: owner-only search of ready, live files (I-5); a claim only for files whose scan has
    a verdict (`verdicts`, default clean); store, release and reap check the claim.

    Search ranks by keyword overlap and then by vector closeness, a stand-in for the SQL's
    reciprocal-rank fusion: tests pin who may see what, not the exact order."""

    attachments: FakeAttachmentRepository
    uploads: dict[UUID, tuple[Requester, UploadedFile]] = field(
        default_factory=dict[UUID, "tuple[Requester, UploadedFile]"]
    )
    verdicts: dict[UUID, Literal["pending", "clean", "blocked"]] = field(
        default_factory=dict[UUID, "Literal['pending', 'clean', 'blocked']"]
    )
    chunks: dict[UUID, list[ChatFileChunk]] = field(
        default_factory=dict[UUID, "list[ChatFileChunk]"]
    )
    locked_at: dict[UUID, datetime] = field(default_factory=dict[UUID, datetime])
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        def purge(attachment_id: UUID) -> None:
            self.chunks.pop(attachment_id, None)

        self.attachments.on_removed = purge

    def add_upload(self, who: Requester, upload: UploadedFile) -> None:
        self.uploads[upload.object_id] = (who, upload)

    async def uploaded_file(self, who: Requester, object_id: UUID) -> UploadedFile | None:
        found = self.uploads.get(object_id)
        return found[1] if found is not None and found[0] == who else None

    async def search(
        self, who: Requester, chat_id: UUID, query: str, dense: Sequence[float], k: int = 10
    ) -> list[ChatFileHit]:
        if not 1 <= k <= CHAT_FILE_SEARCH_MAX:
            return []
        words = set(query.lower().split())
        hits: list[tuple[float, ChatFileHit]] = []
        for a in self.attachments.attachments.values():
            if a.owner != who or a.deleted or a.row.chat_id != chat_id or a.row.status != "ready":
                continue
            for chunk in self.chunks.get(a.row.id, []):
                overlap = len(words & set(chunk.content.lower().split()))
                close = sum(x * y for x, y in zip(dense, chunk.embedding, strict=False))
                score = overlap + close / (1 + abs(close))
                if overlap == 0 and not dense:
                    continue
                hits.append(
                    (
                        score,
                        ChatFileHit(
                            chunk_id=uuid.uuid5(a.row.id, str(chunk.ordinal)),
                            attachment_id=a.row.id,
                            filename=a.row.filename,
                            content=chunk.content,
                            page=chunk.page,
                            breadcrumb=chunk.breadcrumb,
                            score=score,
                        ),
                    )
                )
        hits.sort(key=lambda h: (-h[0], h[1].chunk_id))
        return [h for _, h in hits[:k]]

    async def outline(self, who: Requester, chat_id: UUID, limit: int) -> ChatFileOutline:
        if not 1 <= limit <= CHAT_FILE_SEARCH_MAX:
            return ChatFileOutline(ready=False, chunks=())
        ready = sorted(
            (
                a
                for a in self.attachments.attachments.values()
                if a.owner == who
                and not a.deleted
                and a.row.chat_id == chat_id
                and a.row.status == "ready"
            ),
            key=lambda a: (a.row.created_at, a.row.id),
        )
        hits = [
            ChatFileHit(
                chunk_id=uuid.uuid5(a.row.id, str(chunk.ordinal)),
                attachment_id=a.row.id,
                filename=a.row.filename,
                content=chunk.content,
                page=chunk.page,
                breadcrumb=chunk.breadcrumb,
                score=0.0,
            )
            for a in ready
            for chunk in sorted(self.chunks.get(a.row.id, []), key=lambda c: c.ordinal)
        ]
        if len(hits) > limit:
            return ChatFileOutline(ready=True, chunks=())
        return ChatFileOutline(ready=bool(hits), chunks=tuple(hits))

    async def claim_next(self, worker: str) -> ClaimedChatFile | None:
        waiting = sorted(
            (
                a
                for a in self.attachments.attachments.values()
                if a.row.status == "pending"
                and not a.deleted
                and self.verdicts.get(a.row.object_id, "clean") != "pending"
            ),
            key=lambda a: (a.row.created_at, a.row.id),
        )
        for a in waiting:
            if await self.attachments.mark_ingesting(worker, a.row.id):
                self.locked_at[a.row.id] = self.clock()
                return ClaimedChatFile(
                    attachment_id=a.row.id,
                    object_id=a.row.object_id,
                    kind=a.row.kind,
                    mime=a.row.mime,
                    created_at=a.row.created_at,
                )
        return None

    def _held(self, worker: str, attachment_id: UUID) -> _FakeAttachment | None:
        a = self.attachments.attachments.get(attachment_id)
        if a is None or a.deleted or a.row.status != "ingesting" or a.locked_by != worker:
            return None
        return a

    async def store_chunks(
        self, worker: str, attachment_id: UUID, chunks: Sequence[ChatFileChunk]
    ) -> bool:
        check_chat_file_chunks(chunks)
        if self._held(worker, attachment_id) is None:
            return False
        self.chunks[attachment_id] = list(chunks)
        return True

    async def release(self, worker: str, attachment_id: UUID) -> bool:
        a = self._held(worker, attachment_id)
        if a is None:
            return False
        a.locked_by = None
        a.row = replace(a.row, status="pending", updated_at=datetime.now(UTC))
        self.chunks.pop(attachment_id, None)
        return True

    async def reap(self, older_than: timedelta) -> int:
        if older_than < timedelta(minutes=1):
            return 0
        cutoff, reaped = self.clock() - older_than, 0
        for a in self.attachments.attachments.values():
            since = self.locked_at.get(a.row.id)
            if a.row.status == "ingesting" and since is not None and since < cutoff:
                a.locked_by = None
                a.row = replace(a.row, status="pending")
                self.chunks.pop(a.row.id, None)
                reaped += 1
        return reaped


@dataclass
class FakeIngestionQueue:
    """`IngestionQueue` in memory, with the SQL functions' claim, backoff and lock rules."""

    jobs: dict[UUID, IngestionJobRow] = field(default_factory=lambda: {})
    locked_by: dict[UUID, str] = field(default_factory=lambda: {})
    not_before: dict[UUID, datetime] = field(default_factory=lambda: {})
    finished: dict[UUID, datetime] = field(default_factory=lambda: {})
    max_attempts: dict[UUID, int] = field(default_factory=lambda: {})
    created: dict[UUID, datetime] = field(default_factory=lambda: {})
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)  # a test moves time

    async def create(self, job: NewIngestionJob) -> IngestionJobRow:
        check_new_job(job)
        existing = await self.find_by_key(job.idempotency_key)
        if existing is not None:
            if existing.request_fingerprint not in {None, job.request_fingerprint}:
                raise IdempotencyKeyReusedError("idempotency key already used for another request")
            return existing
        row = IngestionJobRow(
            id=uuid.uuid4(),
            collection_id=job.collection_id,
            object_id=job.object_id,
            status="queued",
            attempts=0,
            idempotency_key=job.idempotency_key,
            request_fingerprint=job.request_fingerprint,
            doc_family_id=job.doc_family_id,
            source_ext=job.source_ext,
            effective_from=job.effective_from,
            effective_to=job.effective_to,
        )
        self.jobs[row.id] = row
        self.max_attempts[row.id] = job.max_attempts
        self.created[row.id] = self.clock()
        return row

    async def get(self, job_id: UUID) -> IngestionJobRow | None:
        return self.jobs.get(job_id)

    async def heartbeat(self, job_id: UUID, worker: str) -> bool:
        return self._held(job_id, worker) is not None

    async def find_by_key(self, idempotency_key: str) -> IngestionJobRow | None:
        return next((j for j in self.jobs.values() if j.idempotency_key == idempotency_key), None)

    async def claim(self, worker: str) -> IngestionJobRow | None:
        now = self.clock()
        for job in self.jobs.values():
            if job.status == "queued" and self.not_before.get(job.id, now) <= now:
                claimed = replace(job, status="running", attempts=job.attempts + 1, error_code=None)
                self.jobs[job.id] = claimed
                self.locked_by[job.id] = worker
                return claimed
        return None

    def _held(self, job_id: UUID, worker: str) -> IngestionJobRow | None:
        job = self.jobs.get(job_id)
        if job is None or job.status != "running" or self.locked_by.get(job_id) != worker:
            return None
        return job

    def _release(self, row: IngestionJobRow, *, terminal: bool) -> None:
        self.jobs[row.id] = row
        self.locked_by.pop(row.id, None)
        if terminal:
            self.finished[row.id] = datetime.now(UTC)

    async def complete(
        self,
        job_id: UUID,
        worker: str,
        *,
        chunk_count: int,
        document_id: UUID | None,
        version_id: UUID | None,
    ) -> bool:
        job = self._held(job_id, worker)
        if job is None:
            return False
        done = replace(
            job,
            status="done",
            chunk_count=chunk_count,
            document_id=document_id or job.document_id,
            document_version_id=version_id,
        )
        self._release(done, terminal=True)
        return True

    async def fail(
        self, job_id: UUID, worker: str, *, error_code: str, detail: str | None
    ) -> IngestionStatus | None:
        job = self._held(job_id, worker)
        if job is None:
            return None
        status: IngestionStatus = (
            "failed" if job.attempts >= self.max_attempts[job_id] else "queued"
        )
        if status == "queued":
            backoff = min(900, 30 * 2 ** (max(job.attempts, 1) - 1))
            self.not_before[job_id] = self.clock() + timedelta(seconds=backoff)
        failed = replace(
            job,
            status=status,
            error_code=error_code,
            failure_detail=detail,
            failure_retryable=status == "queued",
        )
        self._release(failed, terminal=status == "failed")
        return status

    async def defer(  # noqa: PLR0913 - one job, who holds it, when and for how long
        self,
        job_id: UUID,
        worker: str,
        *,
        delay: timedelta,
        wait_limit: timedelta,
        error_code: str,
        detail: str,
    ) -> IngestionStatus | None:
        job = self._held(job_id, worker)
        if job is None:
            return None
        now = self.clock()
        if now - self.created[job_id] > wait_limit:
            return await self.fail(job_id, worker, error_code=error_code, detail=SCAN_TIMEOUT)
        waiting = replace(
            job,
            status="queued",
            attempts=max(job.attempts - 1, 0),
            error_code=error_code,
            failure_detail=detail,
            failure_retryable=True,
        )
        self.not_before[job_id] = now + delay
        self._release(waiting, terminal=False)
        return "queued"

    async def quarantine(
        self, job_id: UUID, worker: str, *, error_code: str, detail: str | None
    ) -> bool:
        job = self._held(job_id, worker)
        if job is None:
            return False
        held = replace(
            job,
            status="quarantined",
            error_code=error_code,
            failure_detail=detail,
            failure_retryable=False,
        )
        self._release(held, terminal=True)
        return True

    async def quarantined(self, limit: int) -> list[IngestionJobRow]:
        return self.finished_as(("quarantined", "failed"), limit)

    def finished_as(
        self, statuses: tuple[IngestionStatus, ...], limit: int
    ) -> list[IngestionJobRow]:
        """Jobs in one of `statuses`, most recently finished first."""
        found = [j for j in self.jobs.values() if j.status in statuses]
        found.sort(key=lambda j: self.finished.get(j.id, datetime.min.replace(tzinfo=UTC)))
        return list(reversed(found))[: max(1, min(limit, 500))]

    def hold(  # noqa: PLR0913 - mirrors hold_ingestion_job
        self,
        job_id: UUID,
        worker: str,
        *,
        chunk_count: int,
        document_id: UUID,
        version_id: UUID,
        findings: tuple[HeldFinding, ...],
        personal_data: bool = False,
    ) -> bool:
        """`hold_ingestion_job`: the claimed job becomes `held`, with its draft and findings,
        or with none for personal data (migration 0034)."""
        job = self._held(job_id, worker)
        if job is None:
            return False
        held = replace(
            job,
            status="held",
            chunk_count=chunk_count,
            document_id=document_id,
            document_version_id=version_id,
            findings=findings,
            error_code="personal_data" if personal_data else "low_quality",
            failure_detail="personal_data_review" if personal_data else "digit_mismatch",
            failure_retryable=False,
        )
        self._release(held, terminal=True)
        return True

    def decide(self, job_id: UUID, decision: Literal["accepted", "rejected"]) -> None:
        """What accept and reject do to a held job's row (the caller checked it is held)."""
        job = self.jobs[job_id]
        if decision == "accepted":
            decided = replace(
                job, status="done", error_code=None, failure_detail=None, failure_retryable=None
            )
        else:
            decided = replace(job, status="rejected")
        self.jobs[job_id] = replace(decided, decision=decision, decided_at=self.clock())
        self.finished[job_id] = datetime.now(UTC)

    async def reap(self, stale_after: timedelta) -> int:
        del stale_after  # the fake has no heartbeats: nothing is ever stale
        return 0


@dataclass
class FakeHeldReview:
    """`HeldReview` over one organisation's `FakeIngestionQueue` and the `FakeChunkRepository`
    that holds its drafts, with migration 0022's rules: readers and deciders by role, a
    decision only on a held job, the uploader never accepts, an older draft never goes over
    newer content, and every decision leaves an outbox row of ids and counts."""

    queue: FakeIngestionQueue
    chunks: FakeChunkRepository
    org_id: UUID
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)  # the acceptance instant
    uploaded_by: dict[UUID, UUID] = field(default_factory=lambda: {})  # job -> who started it
    outbox: list[tuple[str, dict[str, object]]] = field(default_factory=lambda: [])

    def _reads(self, caller: Caller) -> bool:
        return caller.org_id == self.org_id and bool(caller.roles & HELD_READERS)

    async def held(self, caller: Caller, limit: int) -> list[IngestionJobRow]:
        return self.queue.finished_as(("held",), limit) if self._reads(caller) else []

    async def get(self, caller: Caller, job_id: UUID) -> IngestionJobRow | None:
        return self.queue.jobs.get(job_id) if self._reads(caller) else None

    def _held_job(self, caller: Caller, job_id: UUID) -> IngestionJobRow | ReviewOutcome:
        if caller.user_id is None or not caller.roles & DECIDERS:
            raise PermissionError("only a knowledge owner decides a held ingestion")
        job = self.queue.jobs.get(job_id)
        if job is None or caller.org_id != self.org_id:
            return "not_found"
        return job if job.status == "held" else "not_held"

    def _record(self, topic: str, caller: Caller, job: IngestionJobRow) -> None:
        self.outbox.append(
            (
                topic,
                {
                    "job_id": str(job.id),
                    "document_id": str(job.document_id),
                    "document_version_id": str(job.document_version_id),
                    "chunk_count": job.chunk_count,
                    "finding_count": len(job.findings),
                    "actor_id": str(caller.user_id),
                },
            )
        )

    async def accept(self, caller: Caller, job_id: UUID) -> ReviewOutcome:
        job = self._held_job(caller, job_id)
        if not isinstance(job, IngestionJobRow):
            return job
        if job.document_version_id is None:
            raise LookupError("the held draft is missing")
        if self.uploaded_by.get(job_id) == caller.user_id:
            return "self_approval"
        outcome = self.chunks.accept_draft(
            job.document_version_id, at=self.clock() if job.effective_from is None else None
        )
        if outcome == "accepted":
            self.queue.decide(job_id, "accepted")
            self._record("audit.ingestion_accepted", caller, job)
        return outcome

    async def reject(self, caller: Caller, job_id: UUID) -> ReviewOutcome:
        job = self._held_job(caller, job_id)
        if not isinstance(job, IngestionJobRow):
            return job
        if job.document_version_id is None:
            raise LookupError("the held draft is missing")
        self.chunks.discard_draft(job.document_version_id)
        self.queue.decide(job_id, "rejected")
        self._record("audit.ingestion_rejected", caller, job)
        return "rejected"


@dataclass
class _FakeCollection:
    summary: CollectionSummary
    description: str
    audience: tuple[str, ...]
    created_at: datetime
    active: bool = True
    documents: list[CollectionDocumentRow] = field(default_factory=lambda: [])
    settings: CollectionSettings = field(default_factory=CollectionSettings)
    sources: list[str] = field(default_factory=lambda: ["upload"])  # source kinds
    # SHA-256 of the objects of jobs that did not end in a refusal (`intake`'s duplicates).
    contents: set[str] = field(default_factory=set[str])


@dataclass(frozen=True, slots=True)
class FakeStoredObject:
    """What `FakeCollectionAdmin.intake` reads of a stored object."""

    size_bytes: int
    media_type: str
    sha256: str


@dataclass
class FakeCollectionAdmin:
    """`CollectionAdmin` for one organisation, with the policies' rules: readers and writers by
    role (anyone else sees nothing, or is refused), names unique in any case, audience groups
    only from the organisation's, and an outbox row of ids and codes for every create."""

    org_id: UUID
    groups_by_name: dict[str, int] = field(default_factory=lambda: {})  # name -> members
    users: dict[UUID, str] = field(default_factory=lambda: {})  # id -> display name
    rows: dict[UUID, _FakeCollection] = field(default_factory=lambda: {})
    outbox: list[tuple[str, dict[str, object]]] = field(default_factory=lambda: [])
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    departments_by_id: dict[UUID, str] = field(default_factory=lambda: {})  # id -> name
    # Users who may own a collection (active, a writer's role), with their department's name.
    writers: dict[UUID, str] = field(default_factory=lambda: {})
    objects: dict[UUID, FakeStoredObject] = field(default_factory=lambda: {})

    def add_content(self, collection_id: UUID, sha256: str) -> None:
        """A job holding an object with these bytes is in the collection (tests)."""
        self.rows[collection_id].contents.add(sha256)

    def _reads(self, caller: Caller) -> bool:
        return caller.org_id == self.org_id and bool(caller.roles & COLLECTION_READERS)

    def add_document(self, collection_id: UUID, row: CollectionDocumentRow) -> None:
        """What a published document or an ingestion job puts in the collection (tests)."""
        found = self.rows[collection_id]
        found.documents.append(row)
        rows = found.documents
        published = sum(1 for r in rows if r.state in {"live", "scheduled", "retired"})
        # Every row came from an ingestion job, made about when the row was.
        latest = max([found.summary.last_activity, *(r.at for r in rows)])
        found.summary = replace(
            found.summary,
            documents=published,
            reading=any(r.state == "processing" for r in rows),
            last_activity=latest,
        )

    async def collections(self, caller: Caller) -> list[CollectionSummary]:
        if not self._reads(caller):
            return []
        found = sorted(
            (row for row in self.rows.values() if row.active),
            key=lambda row: row.created_at,
            reverse=True,
        )
        return [row.summary for row in found]

    async def collection(self, caller: Caller, collection_id: UUID) -> CollectionDetailRow | None:
        found = self.rows.get(collection_id)
        if found is None or not self._reads(caller):
            return None
        documents = sorted(found.documents, key=lambda r: r.at, reverse=True)
        return CollectionDetailRow(
            summary=found.summary,
            description=found.description,
            audience=found.audience,
            documents=tuple(documents[:COLLECTION_DOCUMENTS_MAX]),
            settings=found.settings,
        )

    async def create(self, caller: Caller, new: NewCollection) -> CollectionSummary:
        check_new_collection(new)
        if caller.user_id is None:
            raise PermissionError("a collection is created by a person")
        if caller.org_id == self.org_id and bool(caller.roles & COLLECTION_READERS):
            taken = {row.summary.name.lower() for row in self.rows.values()}
            if new.name.lower() in taken:
                raise CollectionNameTakenError("the name is taken")
        missing = sum(1 for group in new.audience if group not in self.groups_by_name)
        if caller.org_id != self.org_id:
            missing = len(new.audience)  # another organisation's groups are not visible
        if missing:
            raise UnknownGroupsError(missing)
        if new.department_id is not None and new.department_id not in self.departments_by_id:
            raise UnknownDepartmentError("not this organisation's department")
        owner = new.owner_user_id or caller.user_id
        if owner != caller.user_id and owner not in self.writers:
            raise InvalidOwnerError("not an active knowledge owner or platform admin")
        if caller.org_id != self.org_id or not caller.roles & COLLECTION_WRITERS:
            raise PermissionError("creating a collection needs a writer's role")
        now = self.clock()
        department = new.department_id
        summary = CollectionSummary(
            id=uuid.uuid4(),
            name=new.name,
            privacy_class=new.privacy_class,
            owner_user_id=owner,
            owner_name=self.users.get(owner, ""),
            documents=0,
            last_activity=now,
            reading=False,
            department_id=department,
            department_name="" if department is None else self.departments_by_id[department],
        )
        self.rows[summary.id] = _FakeCollection(
            summary, new.description or "", new.audience, now, settings=new.settings
        )
        settings = new.settings
        self.outbox.append(
            (
                "audit.collection_created",
                {
                    "collection_id": str(summary.id),
                    "privacy_class": new.privacy_class,
                    "group_count": len(new.audience),
                    "actor_id": str(caller.user_id),
                    "owner_id": str(owner),
                    "department_id": None if department is None else str(department),
                    "personal_data": settings.personal_data,
                    "effective_from_rule": settings.effective_from_rule,
                    "skip_duplicates": settings.skip_duplicates,
                    "extension_count": len(settings.include_extensions),
                    "pattern_count": len(settings.exclude_patterns),
                },
            )
        )
        return summary

    async def groups(self, caller: Caller) -> list[GroupInfo]:
        if caller.org_id != self.org_id:
            return []
        return [GroupInfo(name, members) for name, members in sorted(self.groups_by_name.items())]

    async def departments(self, caller: Caller) -> list[DepartmentInfo]:
        if caller.org_id != self.org_id:
            return []
        found = [DepartmentInfo(key, name) for key, name in self.departments_by_id.items()]
        return sorted(found, key=lambda d: (d.name.lower(), d.id))

    async def owners(self, caller: Caller) -> list[OwnerInfo]:
        if caller.org_id != self.org_id:
            return []
        found = [
            OwnerInfo(key, self.users.get(key, ""), department)
            for key, department in self.writers.items()
        ]
        return sorted(found, key=lambda o: (o.name.lower(), o.id))

    async def intake(
        self, caller: Caller, collection_ref: str, object_id: UUID
    ) -> CollectionIntake | None:
        if not self._reads(caller):
            return None
        stored = self.objects.get(object_id)
        found = next(
            (
                row
                for row in self.rows.values()
                if row.active
                and (str(row.summary.id) == collection_ref or row.summary.name == collection_ref)
            ),
            None,
        )
        if found is None or stored is None:
            return None
        return CollectionIntake(
            collection_id=found.summary.id,
            settings=found.settings,
            size_bytes=stored.size_bytes,
            media_type=stored.media_type,
            duplicate=stored.sha256 in found.contents,
        )


@dataclass
class _FakeShelf:
    collection: ReadableCollection
    audience: frozenset[str]
    active: bool = True
    documents: list[PublishedDocument] = field(default_factory=lambda: [])


@dataclass
class FakeKnowledgeReader:
    """`KnowledgeReader` for one organisation, with the policies' rules: a collection is
    readable when it is active and its audience overlaps the caller's groups; roles give no
    extra reach, and a caller without groups sees nothing. Only published documents are added
    (`add_document`), as only versions in force reach the real list."""

    org_id: UUID
    rows: dict[UUID, _FakeShelf] = field(default_factory=lambda: {})

    def add_collection(
        self, collection: ReadableCollection, audience: frozenset[str], *, active: bool = True
    ) -> None:
        self.rows[collection.id] = _FakeShelf(collection, audience, active)

    def add_document(self, collection_id: UUID, document: PublishedDocument) -> None:
        shelf = self.rows[collection_id]
        shelf.documents.append(document)
        shelf.collection = replace(
            shelf.collection,
            documents=len(shelf.documents),
            updated_at=max(shelf.collection.updated_at, document.published_at),
        )

    def _readable(self, caller: Caller, collection_id: UUID) -> _FakeShelf | None:
        shelf = self.rows.get(collection_id)
        if shelf is None or caller.org_id != self.org_id or not shelf.active:
            return None
        return shelf if shelf.audience & caller.groups else None

    async def collections(self, caller: Caller) -> list[ReadableCollection]:
        found = [self._readable(caller, key) for key in self.rows]
        shelves = [shelf.collection for shelf in found if shelf is not None]
        return sorted(shelves, key=lambda row: (row.name.lower(), row.id))

    async def collection(self, caller: Caller, collection_id: UUID) -> ReadableCollection | None:
        shelf = self._readable(caller, collection_id)
        return None if shelf is None else shelf.collection

    async def documents(
        self, caller: Caller, collection_id: UUID
    ) -> list[PublishedDocument] | None:
        shelf = self._readable(caller, collection_id)
        if shelf is None:
            return None
        newest = sorted(shelf.documents, key=lambda d: (d.published_at, d.id), reverse=True)
        return newest[:KNOWLEDGE_DOCUMENTS_MAX]


@dataclass
class FakeKnowledgeSuggestions:
    """`KnowledgeSuggestions` with migration 0037's rules, over a `FakeKnowledgeReader`'s
    collections. `queued` is what the approvals gave Lens to read."""

    reader: FakeKnowledgeReader
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    names: dict[UUID, str] = field(default_factory=lambda: {})  # user -> display name
    # (collection, document family) with a version in force
    in_force: set[tuple[UUID, str]] = field(default_factory=set[tuple[UUID, str]])
    blocked: set[UUID] = field(default_factory=set[UUID])  # objects the scanner stopped
    queued: list[tuple[NewSuggestion, date | None]] = field(default_factory=lambda: [])
    rows: dict[UUID, tuple[NewSuggestion, Suggestion]] = field(default_factory=lambda: {})
    decided: dict[UUID, datetime] = field(default_factory=lambda: {})

    async def suggest(self, caller: Caller, new: NewSuggestion) -> UUID | None:
        if caller.user_id is None:
            raise PermissionError("no signed-in user")
        if await self.reader.collection(caller, new.collection_id) is None:
            return None
        if "\x00" in new.file_name.value + (new.reason.value if new.reason else ""):
            raise ValueError("PostgreSQL text fields cannot contain NUL (0x00) bytes")
        if new.object_id in self.blocked:
            raise BlockedFileError
        waiting = self._waiting(caller)
        for row in waiting:
            if (row.collection_id, row.object_id) == (new.collection_id, new.object_id):
                return row.id
        if len(waiting) >= SUGGESTIONS_WAITING_MAX:
            raise TooManySuggestionsError
        made = Suggestion(
            id=uuid.uuid4(),
            collection_id=new.collection_id,
            object_id=new.object_id,
            file_name=new.file_name.value,
            source_ext=new.source_ext,
            reason=None if new.reason is None else new.reason.value,
            sent_by=caller.user_id,
            sent_by_name=self.names.get(caller.user_id, ""),
            sent_at=self.clock(),
            status="waiting",
            mine=False,
            replaces=False,
        )
        self.rows[made.id] = (new, made)
        return made.id

    def _waiting(self, caller: Caller) -> list[Suggestion]:
        return [
            row
            for _, row in self.rows.values()
            if row.sent_by == caller.user_id and row.id not in self.decided
        ]

    async def waiting(self, caller: Caller) -> int:
        return len(self._waiting(caller))

    def _replaces(self, new: NewSuggestion, row: Suggestion) -> bool:
        name = (new.collection_id, new.doc_family_id)
        others = [n for n, r in self.rows.values() if r.id != row.id and r.id not in self.decided]
        others += [n for n, _ in self.queued]
        return name in self.in_force or name in {(n.collection_id, n.doc_family_id) for n in others}

    async def visible(self, caller: Caller, collection_id: UUID | None = None) -> list[Suggestion]:
        return (await self._visible(caller, collection_id))[:SUGGESTIONS_SHOWN_MAX]

    async def one(
        self, caller: Caller, collection_id: UUID, suggestion_id: UUID
    ) -> Suggestion | None:
        rows = await self._visible(caller, collection_id)
        return next((row for row in rows if row.id == suggestion_id), None)

    async def _visible(self, caller: Caller, collection_id: UUID | None) -> list[Suggestion]:
        open_to_caller = {row.id for row in await self.reader.collections(caller)}
        found: list[Suggestion] = []
        for new, row in self.rows.values():
            mine = row.sent_by == caller.user_id
            told = row.status == "waiting" or (
                mine and self.clock() - self.decided[row.id] < SUGGESTION_REJECTED_SHOWN
            )
            if (
                row.collection_id in open_to_caller
                and collection_id in {None, row.collection_id}
                and (mine or caller.roles & DECIDERS)
                and told
            ):
                found.append(replace(row, mine=mine, replaces=self._replaces(new, row)))
        return sorted(found, key=lambda row: row.sent_at)

    async def decide(
        self,
        caller: Caller,
        collection_id: UUID,
        suggestion_id: UUID,
        *,
        approve: bool,
        effective_from: date | None = None,
    ) -> SuggestionOutcome:
        if caller.user_id is None or not caller.roles & DECIDERS:
            raise PermissionError("only a knowledge owner decides a suggestion")
        found = self.rows.get(suggestion_id)
        if (
            found is None
            or found[1].collection_id != collection_id
            or await self.reader.collection(caller, collection_id) is None
        ):
            return "not_found"
        new, row = found
        if suggestion_id in self.decided:
            return "already_decided"
        if row.sent_by == caller.user_id:
            return "self_approval"
        if approve and new.object_id in self.blocked:
            return "blocked"
        self.decided[suggestion_id] = self.clock()
        if approve:
            self.queued.append((new, effective_from))
            del self.rows[suggestion_id]
            return "approved"
        self.rows[suggestion_id] = (new, replace(row, status="rejected"))
        return "rejected"


@dataclass
class FakeObjectStore:
    """`ObjectStore` and `ObjectLifecycle` in memory, with the adapters' rules: one id per
    owner, privacy class and content; verdicts final and explained; holds block release; links
    only for clean `PUB`/`ORG` objects. Role checks are the database's and are not modelled."""

    objects: dict[UUID, bytes] = field(default_factory=lambda: {})
    privacy: dict[UUID, PrivacyClass] = field(default_factory=lambda: {})
    buckets: dict[UUID, str] = field(default_factory=lambda: {})
    status: dict[UUID, str] = field(default_factory=lambda: {})
    holds: set[UUID] = field(default_factory=set[UUID])
    identity: dict[UUID, tuple[object, ...]] = field(default_factory=lambda: {})
    uploader: dict[UUID, UUID | None] = field(default_factory=lambda: {})
    reasons: dict[UUID, BlockReason | None] = field(default_factory=lambda: {})
    retention: dict[UUID, datetime | None] = field(default_factory=lambda: {})

    async def put(  # noqa: PLR0913 - mirrors the port
        self,
        data: Upload,
        *,
        mime: str,
        privacy_class: PrivacyClass,
        owner: ObjectOwner | None = None,
        display_name: MaskedText | None = None,
        created_by: UUID | None = None,
        retention_until: datetime | None = None,
    ) -> UUID:
        if not MIME.fullmatch(mime):
            raise ValueError("mime must look like type/subtype")
        if display_name is not None:
            require_masked(display_name, "file name")
        if not isinstance(data, bytes):
            data.seek(0)
            data = data.read()
        same = (owner, privacy_class, hashlib.sha256(data).hexdigest())
        for object_id, identity in self.identity.items():
            if identity == same and object_id in self.objects:
                return object_id
        object_id = uuid.uuid4()
        self.identity[object_id] = same
        self.uploader[object_id] = created_by
        self.objects[object_id] = data
        self.privacy[object_id] = privacy_class
        self.buckets[object_id] = "ut-quarantine"
        self.status[object_id] = "pending"
        self.retention[object_id] = retention_until
        return object_id

    def _live(self, object_id: UUID) -> bytes:
        try:
            return self.objects[object_id]
        except KeyError:
            raise LookupError("no such object") from None

    async def get(self, object_id: UUID) -> bytes:
        return self._read(object_id, scanning=False)

    async def get_for_scan(self, object_id: UUID) -> bytes:
        return self._read(object_id, scanning=True)

    def _read(self, object_id: UUID, *, scanning: bool) -> bytes:
        data = self._live(object_id)
        if self.status[object_id] == "blocked":
            raise PermissionError("the scanner blocked this object")
        if self.status[object_id] != "clean" and not scanning:
            raise ScanPending("the scan has not finished")
        return data

    async def record_verdict(
        self,
        object_id: UUID,
        verdict: ScanVerdict,
        *,
        move_to: CleanBucket,
        engine: str,
        reason: BlockReason | None = None,
    ) -> None:
        if not SCAN_ENGINE.fullmatch(engine):
            raise ValueError("engine must name the scanner and signature version")
        if (verdict == "blocked") != (reason is not None):
            raise ValueError("a block needs a reason; a clean verdict has none")
        self._live(object_id)
        if self.status[object_id] != "pending":
            raise ValueError("a scan verdict is final")
        self.status[object_id] = verdict
        self.reasons[object_id] = reason
        if verdict == "clean":
            self.buckets[object_id] = move_to

    async def usage(self, created_by: UUID) -> ObjectUsage:
        mine = [data for i, data in self.objects.items() if self.uploader.get(i) == created_by]
        return ObjectUsage(files=len(mine), bytes=sum(len(data) for data in mine))

    async def pending(self, limit: int = 50) -> list[PendingObject]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be 1 to 1000")
        waiting = [i for i, st in self.status.items() if st == "pending" and i in self.objects]
        return [
            PendingObject(i, o.kind if isinstance(o := self.identity[i][0], ObjectOwner) else None,
                          len(self.objects[i]), self.privacy[i])
            for i in waiting[:limit]
        ]  # fmt: skip

    async def release(self, object_id: UUID) -> bool:
        self._live(object_id)
        if object_id in self.holds:
            raise PermissionError("the object is under a legal hold")
        del self.objects[object_id]
        return True

    async def release_expired(self, now: datetime, limit: int = 100) -> int:
        require_aware(now)
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be 1 to 1000")
        due = sorted(
            (until, i)
            for i, until in self.retention.items()
            if until is not None and until <= now and i in self.objects and i not in self.holds
        )[:limit]
        for _, object_id in due:
            await self.release(object_id)
        return len(due)

    async def set_legal_hold(self, object_id: UUID, held: bool) -> None:
        self._live(object_id)
        (self.holds.add if held else self.holds.discard)(object_id)

    async def download_link(self, object_id: UUID, seconds: int = LINK_SECONDS_MAX) -> str | None:
        if not 1 <= seconds <= LINK_SECONDS_MAX:
            raise ValueError("a download link lives 1 to 300 seconds")
        self._live(object_id)
        if self.status[object_id] != "clean" or self.privacy[object_id] not in {"PUB", "ORG"}:
            return None
        return f"https://objects.test/{self.buckets[object_id]}/{object_id}?expires={seconds}"


@dataclass
class FakeKnowledgeIntake:
    """`KnowledgeIntake` over a `FakeChunkRepository`, so published versions are visible."""

    chunks: FakeChunkRepository
    org_id: UUID
    collections: dict[UUID, CollectionRef] = field(default_factory=lambda: {})
    families: dict[tuple[UUID, str], UUID] = field(default_factory=lambda: {})
    titles: dict[UUID, str] = field(default_factory=lambda: {})
    objects: set[UUID] = field(default_factory=set[UUID])  # live objects in this organisation
    names: dict[UUID, str] = field(
        default_factory=lambda: {}
    )  # masked names objects were stored under

    async def collection(self, ref: str) -> CollectionRef | None:
        for found in self.collections.values():
            if str(found.id) == ref or found.name == ref:
                return found
        return None

    async def family_document(self, collection_id: UUID, family: str, title: str | None) -> UUID:
        if not family or len(family) > 200:  # the job column's limit
            raise ValueError("family must be 1 to 200 characters")
        document_id = self.families.setdefault((collection_id, family), uuid.uuid4())
        self.chunks.documents[document_id] = self.org_id
        if title is not None:
            self.titles[document_id] = title
        return document_id

    async def version_with_content(
        self, collection_id: UUID, family: str, sha256: str | None
    ) -> UUID | None:
        document_id = self.families.get((collection_id, family))
        if document_id is None:
            return None
        return self.chunks.version_with_content(document_id, sha256)

    async def stored_chunks(self, version_id: UUID) -> list[NewChunk]:
        return [
            NewChunk(
                content=c.content,
                embedding=(),
                audience=c.audience,
                page_start=c.page_start,
                page_end=c.page_end,
                breadcrumb=c.breadcrumb,
                bboxes=c.bboxes,
            )
            for c in self.chunks.retrieval.chunks
            if (c.org_id, c.document_version_id, c.status) == (self.org_id, version_id, "effective")
        ]

    async def object_exists(self, object_id: UUID) -> bool:
        return object_id in self.objects

    async def file_name(self, object_id: UUID) -> str | None:
        return self.names.get(object_id)


@dataclass
class FakeReadings:
    """`ReadingStore` and `ReadingReview` over one organisation's queue, chunks and intake, with
    migration 0036's rules: which reading stands for a document, who may look and answer, and
    what may be read again. Every answer leaves an outbox row of ids."""

    queue: FakeIngestionQueue
    chunks: FakeChunkRepository
    intake: FakeKnowledgeIntake
    saved: dict[UUID, Reading] = field(default_factory=lambda: {})
    accepted: dict[UUID, datetime] = field(default_factory=lambda: {})
    names: dict[UUID, str] = field(default_factory=lambda: {})  # object id -> masked file name
    outbox: list[tuple[str, dict[str, object]]] = field(default_factory=lambda: [])

    async def save(self, job_id: UUID, reading: Reading) -> None:
        self.saved[job_id] = reading
        self.accepted.pop(job_id, None)

    def _reads(self, caller: Caller) -> bool:
        return caller.org_id == self.intake.org_id and bool(caller.roles & HELD_READERS)

    def _family(self, job: IngestionJobRow) -> list[IngestionJobRow]:
        """The jobs of the same document, newest first; a job without a family is its own."""
        return [
            other
            for other in reversed(self.queue.jobs.values())
            if other.id == job.id
            or (
                job.doc_family_id is not None
                and (other.collection_id, other.doc_family_id)
                == (job.collection_id, job.doc_family_id)
            )
        ]

    def _stored(self, job: IngestionJobRow) -> UUID | None:
        """The document this job's family is stored as."""
        if job.collection_id is None or job.doc_family_id is None:
            return None
        return self.intake.families.get((job.collection_id, job.doc_family_id))

    def _documents(self, collection_id: UUID) -> list[DocumentReading]:
        jobs = [j for j in self.queue.jobs.values() if j.collection_id == collection_id]
        newest = [j for j in reversed(jobs) if self._family(j)[0].id == j.id]
        return [self._document(job) for job in newest]

    def _document(self, job: IngestionJobRow) -> DocumentReading:
        stored = self._stored(job)
        version = None if stored is None else self.chunks.current_version(stored)
        read = [j for j in self._family(job) if j.id in self.saved]
        if version is not None:  # only what filled the version people search
            read = [
                j
                for j in read
                if j.status == "done" and (j.document_version_id or j.replaces_version) == version
            ]
        shown = read[0].id if read else None
        return DocumentReading(
            job=job,
            title=None if stored is None else self.intake.titles[stored],
            file_name=self.names.get(job.object_id),
            version_no=None if version is None else self.chunks.version_no(version),
            in_force=version is not None,
            reading=None if shown is None else self.saved[shown],
            reading_job=shown,
            accepted_at=None if shown is None else self.accepted.get(shown),
        )

    async def collections(self, caller: Caller) -> list[CollectionReading]:
        if not self._reads(caller):
            return []
        found: list[CollectionReading] = []
        for ref in sorted(self.intake.collections.values(), key=lambda c: c.name):
            documents = self._documents(ref.id)
            readings = [d.reading for d in documents if d.reading is not None]
            found.append(
                CollectionReading(
                    id=ref.id,
                    name=ref.name,
                    documents=len(documents),
                    parts=sum(r.parts for r in readings),
                    clean=sum(r.clean for r in readings),
                    tables=sum(r.tables for r in readings),
                    tables_clean=sum(r.tables_clean for r in readings),
                    to_check=sum(
                        1
                        for d in documents
                        if d.reading is not None and d.reading.concerns and d.accepted_at is None
                    ),
                )
            )
        return found

    async def documents(
        self, caller: Caller, collection_id: UUID, limit: int
    ) -> list[DocumentReading] | None:
        if not self._reads(caller) or collection_id not in self.intake.collections:
            return None
        return self._documents(collection_id)[: max(1, min(limit, 500))]

    def _require_owner(self, caller: Caller) -> None:
        if caller.user_id is None or not caller.roles & READING_OWNERS:
            raise PermissionError("only a knowledge owner or admin answers a reading")

    async def accept(self, caller: Caller, job_id: UUID) -> bool:
        self._require_owner(caller)
        if caller.org_id != self.intake.org_id or job_id not in self.saved:
            return False
        if job_id not in self.accepted:
            self.accepted[job_id] = self.queue.clock()
            payload: dict[str, object] = {"job_id": str(job_id), "actor_id": str(caller.user_id)}
            self.outbox.append(("audit.reading_accepted", payload))
        return True

    def _published_after(self, job: IngestionJobRow, version: UUID) -> bool:
        """Whether a newer file than this job's published `version`."""
        never = datetime.min.replace(tzinfo=UTC)
        finished = self.queue.finished
        return any(
            n.document_version_id == version
            and n.replaces_version is None
            and finished.get(n.id, never) > finished.get(job.id, never)
            for n in self.queue.jobs.values()
        )

    async def reread(self, caller: Caller, job_id: UUID) -> tuple[RereadOutcome, UUID | None]:
        self._require_owner(caller)
        job = self.queue.jobs.get(job_id)
        if job is None or caller.org_id != self.intake.org_id:
            return "not_found", None
        if any(j.status in {"queued", "running", "held"} for j in self._family(job)):
            return "busy", None
        version: UUID | None = None
        if job.status == "done" or job.replaces_version is not None:
            stored = self._stored(job)
            current = None if stored is None else self.chunks.current_version(stored)
            if current is not None and self._published_after(job, current):
                current = None  # an old file must not take a new one's place
            version = job.replaces_version or job.document_version_id or current
            if version is None or not self.chunks.still_published(version):
                return "version_ended", None
        new = IngestionJobRow(
            id=uuid.uuid4(),
            collection_id=job.collection_id,
            object_id=job.object_id,
            status="queued",
            attempts=0,
            doc_family_id=job.doc_family_id,
            source_ext=job.source_ext,
            effective_from=job.effective_from,
            effective_to=job.effective_to,
            replaces_version=version,
        )
        self.queue.jobs[new.id] = new
        self.queue.max_attempts[new.id] = self.queue.max_attempts[job_id]
        self.queue.created[new.id] = self.queue.clock()
        payload: dict[str, object] = {
            "job_id": str(job_id),
            "new_job_id": str(new.id),
            "document_version_id": None if version is None else str(version),
            "actor_id": str(caller.user_id),
        }
        self.outbox.append(("audit.document_reread", payload))
        return "queued", new.id


@dataclass
class FakeSessionStore:
    """`SessionStore` in memory, with the rules of migrations 0014, 0031 and 0032: directory groups
    replace the user's idp groups, unknown groups map to nothing, inactive users get no session,
    and a session ends at its expiry or after its idle timeout.

    `paths` maps a group's full directory path to its name, for groups such as `/north/billing`
    (`north-billing`). A known group without an entry is at the top level: `hr` is `/hr`."""

    known_groups: frozenset[str]
    paths: dict[str, str] = field(default_factory=lambda: {})  # full path -> group name
    roles: dict[str, frozenset[str]] = field(default_factory=lambda: {})  # subject -> roles
    inactive: set[str] = field(default_factory=set[str])  # subjects
    users: dict[str, UUID] = field(default_factory=lambda: {})
    sessions: dict[bytes, tuple[SignIn, UUID, datetime]] = field(default_factory=lambda: {})
    members: dict[UUID, frozenset[str]] = field(default_factory=lambda: {})  # user -> names
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def _by_path(self, groups: frozenset[str]) -> frozenset[str]:
        nested = set(self.paths.values())
        known = {f"/{name}": name for name in self.known_groups - nested} | self.paths
        return frozenset(known[g] for g in groups if g in known)

    def _live(self, sign_in: SignIn, last_seen: datetime) -> bool:
        return self.now < sign_in.expires_at and self.now < last_seen + sign_in.idle_timeout

    async def sign_in(self, sign_in: SignIn) -> UUID | None:
        if sign_in.subject in self.inactive:
            return None
        user = self.users.setdefault(sign_in.subject, uuid.uuid4())
        names = self.known_groups | set(self.paths.values())
        self.members[user] = self._by_path(sign_in.groups) | (sign_in.groups & names)
        self.sessions[sign_in.session_hash] = (sign_in, user, self.now)
        return user

    async def resolve(self, session_hash: bytes) -> SessionRecord | None:
        found = self.sessions.get(session_hash)
        if found is None:
            return None
        sign_in, user, last_seen = found
        if sign_in.subject in self.inactive or not self._live(sign_in, last_seen):
            return None
        self.sessions[session_hash] = (sign_in, user, self.now)
        return SessionRecord(
            org_id=sign_in.org_id,
            user_id=user,
            subject=sign_in.subject,
            display_name=sign_in.display_name,
            department=None,
            groups=self.members[user],
            roles=self.roles.get(sign_in.subject, frozenset()),
            csrf_hash=sign_in.csrf_hash,
            expires_at=sign_in.expires_at,
        )

    async def end(self, session_hash: bytes) -> bool:
        return self.sessions.pop(session_hash, None) is not None

    async def live_subjects(self, org_id: UUID) -> frozenset[str]:
        return frozenset(
            s.subject
            for s, _, seen in self.sessions.values()
            if s.org_id == org_id and self._live(s, seen)
        )

    async def sync_groups(self, org_id: UUID, subject: str, groups: frozenset[str]) -> None:
        for s, user, _ in self.sessions.values():
            if s.org_id == org_id and s.subject == subject:
                self.members[user] = self._by_path(groups)

    async def end_user_sessions(self, org_id: UUID, subject: str) -> int:
        ended = [
            h
            for h, (s, _, _) in self.sessions.items()
            if (s.org_id, s.subject) == (org_id, subject)
        ]
        for h in ended:
            del self.sessions[h]
        return len(ended)


ADMINS = frozenset({"platform_admin", "security_admin"})


@dataclass
class _FakeConnection:
    info: ConnectionInfo
    org_id: UUID
    tokens: OAuthTokens | None


@dataclass
class FakeConnectionStore:
    """`ConnectionStore` in memory, with migration 0017's rules. A caller without a user is a
    worker and acts for its whole org; tokens are kept as `Secret`s (Postgres seals them)."""

    connectors: dict[UUID, tuple[UUID, str, bool]] = field(default_factory=lambda: {})
    rows: dict[UUID, _FakeConnection] = field(default_factory=lambda: {})
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def _sees(self, caller: Caller, row: _FakeConnection, *, change: bool = False) -> bool:
        if row.org_id != caller.org_id:
            return False
        owner = row.info.owner_user_id
        return (
            caller.user_id is None
            or owner == caller.user_id
            or bool(caller.roles & ADMINS)
            or (owner is None and not change)
        )

    def _visible(
        self, caller: Caller, connection_id: UUID, *, change: bool = False
    ) -> _FakeConnection | None:
        row = self.rows.get(connection_id)
        return row if row is not None and self._sees(caller, row, change=change) else None

    async def add_connector(
        self, caller: Caller, slug: str, display_name: str, kind: ConnectorKind
    ) -> UUID:
        if not CONNECTOR_SLUG.match(slug):
            raise ValueError("connector slug must be lowercase letters, digits and dashes")
        if "platform_admin" not in caller.roles:
            raise PermissionError("only a platform admin adds connectors")
        if any(o == caller.org_id and s == slug for o, s, _ in self.connectors.values()):
            raise ValueError("connector slug already used in this organisation")
        connector = uuid.uuid4()
        self.connectors[connector] = (caller.org_id, slug, True)
        return connector

    async def connect(
        self, caller: Caller, connector_id: UUID, tokens: OAuthTokens, *, shared: bool = False
    ) -> ConnectionInfo:
        if caller.user_id is None:
            raise ValueError("this action needs a signed-in user, not a worker")
        if shared and "platform_admin" not in caller.roles:
            raise PermissionError("only a platform admin connects for the whole organisation")
        known = self.connectors.get(connector_id)
        if known is None or known[0] != caller.org_id or not known[2]:
            raise ValueError("no such enabled connector in this organisation")
        owner = None if shared else caller.user_id
        for row in self.rows.values():
            i = row.info
            same = (row.org_id, i.connector_id, i.owner_user_id)
            if same == (caller.org_id, connector_id, owner) and i.status != "revoked":
                row.info = replace(
                    i,
                    status="connected",
                    token_epoch=i.token_epoch + 1,
                    access_expires_at=tokens.expires_at,
                    scopes=tokens.scopes,
                )
                row.tokens = tokens
                return row.info
        info = ConnectionInfo(uuid.uuid4(), connector_id, owner, "connected", 1,
                              tokens.expires_at, tokens.scopes, self.now)  # fmt: skip
        self.rows[info.id] = _FakeConnection(info, caller.org_id, tokens)
        return info

    async def get(self, caller: Caller, connection_id: UUID) -> ConnectionInfo | None:
        row = self._visible(caller, connection_id)
        return None if row is None else row.info

    async def list_connections(self, caller: Caller) -> list[ConnectionInfo]:
        return [r.info for r in self.rows.values() if self._sees(caller, r)]

    async def tokens(self, caller: Caller, connection_id: UUID) -> ConnectionTokens | None:
        row = self._visible(caller, connection_id)
        if row is None or row.tokens is None or not self.connectors[row.info.connector_id][2]:
            return None
        return ConnectionTokens(connection_id, row.info.token_epoch, row.tokens)

    async def refresh(
        self, caller: Caller, connection_id: UUID, *, epoch: int, tokens: OAuthTokens
    ) -> bool:
        row = self._visible(caller, connection_id, change=True)
        if row is None or row.tokens is None or row.info.token_epoch != epoch:
            return False
        refresh_token = tokens.refresh_token or row.tokens.refresh_token
        row.tokens = replace(tokens, refresh_token=refresh_token)
        row.info = replace(row.info, status="connected", access_expires_at=tokens.expires_at,
                           scopes=tokens.scopes)  # fmt: skip
        return True

    async def revoke(self, caller: Caller, connection_id: UUID) -> bool:
        if caller.user_id is None:
            raise ValueError("this action needs a signed-in user, not a worker")
        row = self._visible(caller, connection_id, change=True)
        if row is None or row.info.status == "revoked":
            return False
        row.tokens = None
        row.info = replace(row.info, status="revoked", token_epoch=row.info.token_epoch + 1)
        return True


@dataclass
class FakePolicyChanges:
    """`PolicyChanges` in memory, with the rules of migration 0009. Changes do not expire. Two
    instances sharing `applied` act as two API processes on one database."""

    applied: dict[tuple[UUID, str, str], list[PolicyVersion]] = field(default_factory=lambda: {})
    open: dict[UUID, tuple[UUID, PolicyChange]] = field(default_factory=lambda: {})  # org, change
    broken: bool = False

    def _live(self, org_id: UUID, key: str, scope: str) -> PolicyVersion | None:
        if self.broken:
            raise ConnectionError("database unavailable")
        versions = self.applied.get((org_id, key, scope))
        return versions[-1] if versions else None

    def _version(self, org_id: UUID, key: str, scope: str) -> int:
        live = self._live(org_id, key, scope)
        return live.version if live else 0

    async def current(self, org_id: UUID, key: str, scope: str = "org") -> PolicyVersion | None:
        return self._live(org_id, key, scope)

    async def propose(  # noqa: PLR0913 - the port's signature
        self, caller: Caller, key: str, value: object, *, base_version: int, reason: str,
        approver_role: str, scope: str = "org",
    ) -> PolicyChange:  # fmt: skip
        check_policy_change(caller, key, scope, reason, approver_role)
        stored = json.loads(policy_change_body(value))
        live = self._version(caller.org_id, key, scope)
        if base_version != live:
            raise PolicyChangeStale(live)
        assert caller.user_id is not None  # noqa: S101 - check_policy_change refused it
        now = datetime.now(UTC)
        change = PolicyChange(uuid4(), key, scope, stored, base_version, caller.user_id, reason,
                              approver_role, now, now + timedelta(days=7))  # fmt: skip
        self.open[change.id] = (caller.org_id, change)
        return change

    async def waiting(self, caller: Caller, key: str, scope: str = "org") -> Sequence[PolicyChange]:
        live = self._version(caller.org_id, key, scope)
        if not caller.roles & (POLICY_ADMINS | {"auditor"}):
            return []
        return [
            replace(c, stale=c.base_version != live)
            for org, c in self.open.values()
            if (org, c.key, c.scope) == (caller.org_id, key, scope)
        ]

    def _find(self, caller: Caller, change_id: UUID) -> PolicyChange:
        org, change = self.open.get(change_id, (None, None))
        if change is None or org != caller.org_id or not caller.roles & POLICY_ADMINS:
            raise LookupError("no such open change")
        return change

    async def approve(self, caller: Caller, change_id: UUID) -> AppliedPolicyChange:
        change = self._find(caller, change_id)
        change.check_approver(caller)
        live = self._version(caller.org_id, change.key, change.scope)
        if change.base_version != live:
            raise PolicyChangeStale(live)
        del self.open[change_id]
        version = PolicyVersion(change.value, live + 1, change_id, datetime.now(UTC))
        self.applied.setdefault((caller.org_id, change.key, change.scope), []).append(version)
        return AppliedPolicyChange(version, change.proposer_id)

    async def reject(self, caller: Caller, change_id: UUID) -> None:
        change = self._find(caller, change_id)
        if caller.user_id != change.proposer_id:
            change.check_approver(caller)
        del self.open[change_id]

    async def history(
        self, caller: Caller, key: str, scope: str = "org", limit: int = 5
    ) -> Sequence[PolicyVersion]:
        self._live(caller.org_id, key, scope)
        if not caller.roles & (POLICY_ADMINS | {"auditor"}):
            return []
        return self.applied.get((caller.org_id, key, scope), [])[::-1][:limit]


@dataclass
class FakeToolPolicyStore:
    """`ToolPolicyStore` in memory, with migration 0018's rules: a person sees and sets only
    their own settings; platform and security admins block a tool for the whole org; a worker
    sees the org's blocks only. Connectors are registered with `add_connector`."""

    connectors: dict[UUID, tuple[UUID, bool]] = field(default_factory=lambda: {})  # org, enabled
    # (org, connector, tool, owner or None for an org-wide block) -> policy
    rows: dict[tuple[UUID, UUID, str, UUID | None], ToolPolicy] = field(default_factory=lambda: {})

    def add_connector(self, org_id: UUID, connector_id: UUID, *, enabled: bool = True) -> None:
        self.connectors[connector_id] = (org_id, enabled)

    def _enabled(self, caller: Caller, connector_id: UUID) -> bool | None:
        found = self.connectors.get(connector_id)
        return found[1] if found is not None and found[0] == caller.org_id else None

    def _visible(self, caller: Caller, connector_id: UUID) -> dict[str, tuple[bool, str | None]]:
        """tool -> (org block, own setting), as RLS shows them to the caller."""
        seen: dict[str, tuple[bool, str | None]] = {}
        for (org, connector, tool, owner), value in self.rows.items():
            if org != caller.org_id or connector != connector_id:
                continue
            block, mine = seen.get(tool, (False, None))
            if owner is None:
                seen[tool] = (True, mine)
            elif owner == caller.user_id:
                seen[tool] = (block, value)
        return seen

    async def policy(self, caller: Caller, connector_id: UUID, tool: str) -> ToolPolicy | None:
        enabled = self._enabled(caller, connector_id)
        if enabled is None or not TOOL_KEY.fullmatch(tool):
            return None
        block, mine = self._visible(caller, connector_id).get(tool, (False, None))
        return tool_effective(enabled, block, mine)

    async def policies(self, caller: Caller, connector_id: UUID) -> dict[str, ToolPolicy]:
        enabled = self._enabled(caller, connector_id)
        if enabled is None:
            return {}
        result: dict[str, ToolPolicy] = {}
        for tool, (block, mine) in sorted(self._visible(caller, connector_id).items()):
            value = tool_effective(enabled, block, mine)
            if value is not None:
                result[tool] = value
        return result

    async def set_policy(
        self, caller: Caller, connector_id: UUID, tool: str, policy: PersonalToolPolicy
    ) -> None:
        if not TOOL_KEY.fullmatch(tool):
            raise ValueError("bad tool key")
        if policy not in ("always", "ask", "blocked"):
            raise ValueError("a person's policy is always, ask or blocked")
        if caller.user_id is None:
            raise PermissionError("a worker has no own tool settings")
        if not self._enabled(caller, connector_id):
            raise ValueError("no such enabled connector in this organisation")
        self.rows[(caller.org_id, connector_id, tool, caller.user_id)] = policy

    async def clear_policy(self, caller: Caller, connector_id: UUID, tool: str) -> bool:
        if caller.user_id is None:
            return False
        return self.rows.pop((caller.org_id, connector_id, tool, caller.user_id), None) is not None

    async def block_for_org(self, caller: Caller, connector_id: UUID, tool: str) -> None:
        if not TOOL_KEY.fullmatch(tool):
            raise ValueError("bad tool key")
        if caller.user_id is None or not caller.roles & ADMINS:
            raise PermissionError("only platform and security admins block tools for everyone")
        if self._enabled(caller, connector_id) is None:
            raise ValueError("no such connector in this organisation")
        self.rows[(caller.org_id, connector_id, tool, None)] = "blockedByAdmin"

    async def unblock_for_org(self, caller: Caller, connector_id: UUID, tool: str) -> bool:
        if caller.user_id is None or not caller.roles & ADMINS:
            raise PermissionError("only platform and security admins block tools for everyone")
        return self.rows.pop((caller.org_id, connector_id, tool, None), None) is not None


def tool_effective(enabled: bool, org_block: bool, mine: str | None) -> ToolPolicy | None:
    """Admin precedence, then the person's own setting; None when nothing is set (#268)."""
    if not enabled or org_block:
        return "blockedByAdmin"
    return cast("ToolPolicy | None", mine)


@dataclass
class FakeMessageEventBuffer:
    """`MessageEventBuffer` in memory with migration 0019's rules: only the owner of a live chat
    appends or replays, a retried `(message_id, seq)` is a no-op, events expire after
    `REPLAY_WINDOW`. Shares chats with a `FakeConversations`; `now` can be moved in tests."""

    conversations: FakeConversations
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    events: dict[tuple[UUID, int], tuple[UUID, UUID, BufferedEvent, datetime]] = field(
        default_factory=dict[tuple[UUID, int], tuple[UUID, UUID, BufferedEvent, datetime]]
    )  # (message_id, seq) -> (chat_id, owner user_id, event, buffered at)

    async def append(
        self, who: Requester, chat_id: UUID, message_id: UUID, event: BufferedEvent
    ) -> bool:
        check_event(event)
        if not self._live(who, chat_id):
            raise LookupError("chat not found for this user")
        if (message_id, event.seq) in self.events:
            return False
        kept = BufferedEvent(event.seq, event.event_type, dict(event.payload))
        self.events[(message_id, event.seq)] = (chat_id, who.user_id, kept, self.now())
        return True

    async def replay(
        self, who: Requester, message_id: UUID, after_seq: int = -1
    ) -> list[BufferedEvent]:
        oldest = self.now() - REPLAY_WINDOW
        found: list[BufferedEvent] = []
        for (message, seq), (chat_id, owner, event, at) in sorted(self.events.items()):
            if message != message_id or seq <= after_seq or at <= oldest or owner != who.user_id:
                continue
            if self._live(who, chat_id):
                found.append(event)
        return found

    def _live(self, who: Requester, chat_id: UUID) -> bool:
        chat = self.conversations.chats.get(chat_id)
        return chat is not None and chat.owner == who and not chat.deleted


@dataclass
class FakeWorkflowStepLog:
    """`WorkflowStepLog` in memory with migration 0019's rules: append-only, a retried
    `(workflow_id, step_key)` is a no-op, each person sees only their own steps."""

    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    steps_by_key: dict[tuple[UUID, str], tuple[Requester, WorkflowStep]] = field(
        default_factory=dict[tuple[UUID, str], tuple[Requester, WorkflowStep]]
    )

    async def record(
        self,
        who: Requester,
        workflow_id: UUID,
        step_key: str,
        step_type: WorkflowStepType,
        payload: Mapping[str, object],
    ) -> bool:
        check_step(step_key, step_type, payload)
        if (workflow_id, step_key) in self.steps_by_key:
            return False
        step = WorkflowStep(step_key, step_type, dict(payload), self.now())
        self.steps_by_key[(workflow_id, step_key)] = (who, step)
        return True

    async def steps(self, who: Requester, workflow_id: UUID) -> list[WorkflowStep]:
        return [s for (w, _), (owner, s) in self.steps_by_key.items()
                if w == workflow_id and owner == who]  # fmt: skip  # insertion order


@dataclass
class _Entry:
    id: UUID
    org_id: UUID
    owner_id: UUID
    parent_id: UUID | None
    kind: Literal["folder", "file"]
    name: str
    object_id: UUID | None
    created_at: datetime
    updated_at: datetime
    trashed_at: datetime | None = None


@dataclass
class FakeFileSpace:
    """`FileSpace` in memory over a `FakeObjectStore`, with migration 0018's rules: owners see
    their own entries; others need a share on the entry or a folder above, nothing above in the
    trash; edit grantees add and rename, only owners move, trash and share."""

    objects: FakeObjectStore = field(default_factory=FakeObjectStore)
    entries: dict[UUID, _Entry] = field(default_factory=lambda: {})
    shares_: dict[UUID, tuple[FileShare, UUID]] = field(default_factory=lambda: {})  # share, org
    quotas: dict[tuple[UUID, UUID], int] = field(default_factory=lambda: {})
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    people: dict[UUID, str] = field(default_factory=lambda: {})  # directory: id -> name
    groups: set[str] = field(default_factory=set[str])
    mimes: dict[UUID, str] = field(default_factory=lambda: {})  # entry id -> type
    # object id -> how far Lens read it into the owner's chats (conversation.attachment)
    readings: dict[UUID, ReadState] = field(default_factory=lambda: {})

    def _access(self, who: Caller, entry_id: UUID) -> FileAccess | None:
        e = self.entries.get(entry_id)
        if e is None or e.org_id != who.org_id:
            return None
        if e.owner_id == who.user_id:
            return "owner"
        chain: list[_Entry] = []
        current: _Entry | None = e
        while current is not None:
            chain.append(current)
            current = self.entries.get(current.parent_id) if current.parent_id else None
        if any(c.trashed_at is not None for c in chain):
            return None
        ids = {c.id for c in chain}
        found = [
            s.access
            for s, org in self.shares_.values()
            if org == who.org_id
            and s.entry_id in ids
            and (s.user_id == who.user_id or (s.group is not None and s.group in who.groups))
        ]
        if not found:
            return None
        return "edit" if "edit" in found else "view"

    def _view(self, who: Caller, e: _Entry) -> FileEntry:
        access = self._access(who, e.id)
        if access is None:
            raise LookupError("not visible to this caller")
        data = self.objects.objects.get(e.object_id) if e.object_id else None
        return FileEntry(
            id=e.id, owner_id=e.owner_id, parent_id=e.parent_id, kind=e.kind,
            name=MaskedText(e.name), access=access, created_at=e.created_at,
            updated_at=e.updated_at, size_bytes=None if data is None else len(data),
            mime=self.mimes.get(e.id),
            scan=cast("ScanState", self.objects.status[e.object_id]) if e.object_id else None,
            trashed_at=e.trashed_at,
            shared=any(s.entry_id == e.id for s, _ in self.shares_.values()),
            object_id=e.object_id,
            reading=self.readings.get(e.object_id) if e.object_id and access == "owner" else None,
        )  # fmt: skip

    @staticmethod
    def _me(who: Caller) -> UUID:
        if who.user_id is None:
            raise PermissionError("a file space belongs to a person; workers have none")
        return who.user_id

    @staticmethod
    def _name(name: MaskedText) -> str:
        require_masked(name, "file name")
        v = name.value
        if not 1 <= len(v) <= 255 or "/" in v or "\\" in v or v in {".", ".."}:
            raise ValueError("a name is 1 to 255 characters, without slashes")
        if any(ord(c) < 0x20 for c in v):
            raise ValueError("a name has no control characters")
        return v

    def _in_trash(self, folder: UUID | None) -> bool:
        while folder is not None:
            e = self.entries[folder]
            if e.trashed_at is not None:
                return True
            folder = e.parent_id
        return False

    def _owner_of(self, who: Caller, parent: UUID | None, *, add: bool) -> UUID:
        if parent is None:
            return self._me(who)
        access = self._access(who, parent)
        p = self.entries.get(parent)
        if access is None or p is None or p.kind != "folder" or p.trashed_at is not None:
            raise LookupError("no such folder")
        if add and access == "view":
            raise PermissionError("this folder is shared with you to view only")
        if add and self._in_trash(parent):
            raise LookupError("that folder is in the trash")
        return p.owner_id

    def _taken(self, owner: UUID, parent: UUID | None, name: str, but: UUID | None = None) -> bool:
        return any(
            e.owner_id == owner and e.parent_id == parent and e.trashed_at is None
            and e.name.lower() == name.lower() and e.id != but
            for e in self.entries.values()
        )  # fmt: skip

    def _add(  # noqa: PLR0913, PLR0917 - one entry's fields
        self, who: Caller, owner: UUID, parent: UUID | None, kind: Literal["folder", "file"],
        name: str, object_id: UUID | None,
    ) -> UUID:  # fmt: skip
        if self._taken(owner, parent, name):
            raise FileExistsInFolderError(name)
        now = self.clock()
        entry = _Entry(uuid.uuid4(), who.org_id, owner, parent, kind, name, object_id, now, now)
        self.entries[entry.id] = entry
        return entry.id

    async def children(self, who: Caller, parent: UUID | None) -> list[FileEntry]:
        owner = self._owner_of(who, parent, add=False)
        found = [
            e for e in self.entries.values()
            if e.trashed_at is None and e.parent_id == parent and e.org_id == who.org_id
            and (parent is not None or e.owner_id == owner)
        ]  # fmt: skip
        found.sort(key=lambda e: (e.kind == "file", e.name.lower(), str(e.id)))
        return [self._view(who, e) for e in found]

    async def get(self, who: Caller, entry_id: UUID) -> FileEntry | None:
        e = self.entries.get(entry_id)
        return None if e is None or self._access(who, entry_id) is None else self._view(who, e)

    async def path(self, who: Caller, entry_id: UUID) -> list[FileEntry]:
        chain: list[FileEntry] = []
        current: UUID | None = entry_id
        while current is not None and (found := await self.get(who, current)) is not None:
            chain.append(found)
            current = found.parent_id
        return chain[::-1]

    async def create_folder(self, who: Caller, parent: UUID | None, name: MaskedText) -> UUID:
        value = self._name(name)
        return self._add(who, self._owner_of(who, parent, add=True), parent, "folder", value, None)

    def _usage(self, org: UUID, owner: UUID) -> SpaceUsage:
        live = trashed = files = 0
        for e in self.entries.values():
            if e.org_id != org or e.owner_id != owner:
                continue
            if e.object_id is not None:
                files += 1
                size = len(self.objects.objects.get(e.object_id, b""))
                if e.trashed_at is None:
                    live += size
                else:
                    trashed += size
        limit = self.quotas.get((org, owner), DEFAULT_QUOTA_BYTES)
        return SpaceUsage(files, live, trashed, limit)

    async def add_file(
        self, who: Caller, parent: UUID | None, name: MaskedText, data: Upload, mime: str
    ) -> UUID:
        value = self._name(name)
        if not isinstance(data, bytes):
            data.seek(0)
            data = data.read()
        owner = self._owner_of(who, parent, add=True)
        if self._taken(owner, parent, value):
            raise FileExistsInFolderError(value)
        room = self._usage(who.org_id, owner)
        if room.bytes + room.trashed_bytes + len(data) > room.bytes_limit:
            raise QuotaExceededError
        object_id = await self.objects.put(
            data, mime=mime, privacy_class="PER", owner=ObjectOwner("user_space", owner),
            display_name=name, created_by=self._me(who),
        )  # fmt: skip
        entry_id = self._add(who, owner, parent, "file", value, object_id)
        self.mimes[entry_id] = mime
        return entry_id

    async def read(self, who: Caller, entry_id: UUID) -> tuple[FileEntry, bytes]:
        found = await self.get(who, entry_id)
        if found is None or found.kind != "file":
            raise LookupError("no such file")
        if found.trashed_at is not None and found.access != "owner":
            raise LookupError("no such file")
        if found.scan == "pending":
            raise FileNotReadyError
        if found.scan == "blocked":
            raise PermissionError("the scanner blocked this file")
        object_id = self.entries[entry_id].object_id
        if object_id is None:
            raise LookupError("no such file")
        return found, await self.objects.get(object_id)

    def _touch(self, e: _Entry, **changes: object) -> None:
        for key, value in changes.items():
            setattr(e, key, value)
        e.updated_at = self.clock()

    async def rename(self, who: Caller, entry_id: UUID, name: MaskedText) -> bool:
        value = self._name(name)
        e = self.entries.get(entry_id)
        if e is None or e.trashed_at is not None or self._access(who, entry_id) not in {
            "owner", "edit"
        }:  # fmt: skip
            return False
        if self._taken(e.owner_id, e.parent_id, value, but=e.id):
            raise FileExistsInFolderError(value)
        self._touch(e, name=value)
        return True

    async def move(self, who: Caller, entry_id: UUID, parent: UUID | None) -> bool:
        me = self._me(who)
        e = self.entries.get(entry_id)
        if parent is not None:
            target = self.entries.get(parent)
            if target is None or target.kind != "folder" or target.owner_id != me:
                raise LookupError("no such folder of yours")
            if self._in_trash(parent):
                raise LookupError("that folder is in the trash")
            up: UUID | None = parent
            while up is not None:
                if up == entry_id:
                    raise ValueError("a folder cannot move into itself")
                up = self.entries[up].parent_id
        if e is None or e.owner_id != me or e.trashed_at is not None or e.org_id != who.org_id:
            return False
        if self._taken(me, parent, e.name, but=e.id):
            raise FileExistsInFolderError(e.name)
        self._touch(e, parent_id=parent)
        return True

    async def trash(self, who: Caller, entry_id: UUID) -> bool:
        e = self.entries.get(entry_id)
        if e is None or e.owner_id != self._me(who) or e.trashed_at is not None:
            return False
        self._touch(e, trashed_at=self.clock())
        return True

    async def restore(self, who: Caller, entry_id: UUID) -> bool:
        e = self.entries.get(entry_id)
        if e is None or e.owner_id != self._me(who) or e.trashed_at is None:
            return False
        target = None if self._in_trash(e.parent_id) else e.parent_id
        if self._taken(e.owner_id, target, e.name, but=e.id):
            raise FileExistsInFolderError(e.name)
        self._touch(e, trashed_at=None, parent_id=target)
        return True

    async def trashed(self, who: Caller) -> list[FileEntry]:
        me = self._me(who)
        found = [
            e for e in self.entries.values()
            if e.owner_id == me and e.org_id == who.org_id and e.trashed_at is not None
            and not (e.parent_id and self.entries[e.parent_id].trashed_at is not None)
        ]  # fmt: skip
        found.sort(key=lambda e: e.trashed_at or e.created_at, reverse=True)
        return [self._view(who, e) for e in found]

    async def share(
        self,
        who: Caller,
        entry_id: UUID,
        access: Literal["view", "edit"],
        *,
        user_id: UUID | None = None,
        group: str | None = None,
    ) -> UUID:
        if (user_id is None) == (group is None):
            raise ValueError("share with one person or one group")
        if group is not None and (not 1 <= len(group) <= 200 or "," in group):
            raise ValueError("a group name is 1 to 200 characters, without commas")
        if user_id == who.user_id:
            raise ValueError("you already own it")
        if self._access(who, entry_id) != "owner":
            raise PermissionError("only the owner shares an entry")
        for sid, (s, _) in list(self.shares_.items()):
            if s.entry_id == entry_id and (s.user_id, s.group) == (user_id, group):
                del self.shares_[sid]
        share = FileShare(uuid.uuid4(), entry_id, access, self.clock(), user_id, group)
        self.shares_[share.id] = (share, who.org_id)
        return share.id

    async def unshare(self, who: Caller, share_id: UUID) -> bool:
        found = self.shares_.get(share_id)
        if found is None or self._access(who, found[0].entry_id) != "owner":
            return False
        del self.shares_[share_id]
        return True

    async def shares(self, who: Caller, entry_id: UUID) -> list[FileShare]:
        owner = self._access(who, entry_id) == "owner"
        return [
            replace(s, user_name=self.people.get(s.user_id) if s.user_id else None)
            for s, org in self.shares_.values()
            if org == who.org_id and s.entry_id == entry_id
            and (owner or s.user_id == who.user_id or (s.group or "") in who.groups)
        ]  # fmt: skip

    async def shared_with_me(self, who: Caller) -> list[FileEntry]:
        direct = {
            s.entry_id for s, org in self.shares_.values()
            if org == who.org_id and (s.user_id == who.user_id or (s.group or "") in who.groups)
        }  # fmt: skip
        found = [
            self.entries[i] for i in direct
            if i in self.entries and self.entries[i].owner_id != who.user_id
            and self.entries[i].trashed_at is None and self._access(who, i) is not None
        ]  # fmt: skip
        found.sort(key=lambda e: (e.kind == "file", e.name.lower(), str(e.id)))
        return [self._view(who, e) for e in found]

    async def directory(self, who: Caller, query: str, limit: int = 10) -> list[DirectoryMatch]:
        needle = query.strip().lower()
        if not needle:
            return []
        people = sorted(
            (name, i) for i, name in self.people.items()
            if needle in name.lower() and i != who.user_id
        )  # fmt: skip
        found = [DirectoryMatch("person", name, i) for name, i in people]
        found += [DirectoryMatch("group", g) for g in sorted(self.groups) if needle in g.lower()]
        return found[:limit]

    async def usage(self, who: Caller) -> SpaceUsage:
        return self._usage(who.org_id, self._me(who))

    async def usage_by_user(self, who: Caller) -> list[UserSpaceUsage]:
        if who.roles.isdisjoint({"platform_admin", "auditor"}):
            return []
        owners = {e.owner_id for e in self.entries.values() if e.org_id == who.org_id}
        rows = [
            UserSpaceUsage(o, *astuple_usage(self._usage(who.org_id, o)), self.people.get(o))
            for o in owners
        ]
        return sorted(rows, key=lambda u: (-u.bytes, str(u.user_id)))

    async def set_quota(self, who: Caller, user_id: UUID, bytes_limit: int) -> None:
        if "platform_admin" not in who.roles:
            raise PermissionError("only a platform admin sets storage limits")
        if bytes_limit < 0:
            raise ValueError("a limit is zero or more bytes")
        self.quotas[(who.org_id, user_id)] = bytes_limit

    async def purge_trash(self, now: datetime, limit: int = 100) -> int:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be 1 to 1000")
        cutoff = now - timedelta(days=TRASH_DAYS)
        old = sorted(
            (e for e in self.entries.values() if e.trashed_at and e.trashed_at < cutoff),
            key=lambda e: e.trashed_at or now,
        )[:limit]
        doomed = {e.id for e in old}
        changed = True
        while changed:
            more = {e.id for e in self.entries.values() if e.parent_id in doomed} - doomed
            changed = bool(more)
            doomed |= more
        for i in doomed:
            del self.entries[i]
        used = {e.object_id for e in self.entries.values()}
        for object_id, identity in list(self.objects.identity.items()):
            owner = identity[0]
            if (
                isinstance(owner, ObjectOwner)
                and owner.kind == "user_space"
                and (object_id not in used and object_id in self.objects.objects)
            ):
                await self.objects.release(object_id)
        return len(old)


def astuple_usage(u: SpaceUsage) -> tuple[int, int, int, int]:
    return (u.files, u.bytes, u.trashed_bytes, u.bytes_limit)


EICAR: Final = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


@dataclass
class FakeVirusScanner:
    """Blocks anything containing the EICAR test string; `up=False` is a scanner outage."""

    up: bool = True
    seen: int = 0

    async def scan(self, data: bytes) -> ScanResult:
        if not self.up:
            raise ScannerUnavailableError("virus scanner unavailable")
        self.seen += 1
        if EICAR in data:
            return ScanResult(clean=False, engine="fake:1", reason="malware")
        return ScanResult(clean=True, engine="fake:1")


# --------------------------------------------------------------- ADR 0029 artifacts


@dataclass
class _FakeArtifactRow:
    """One row in the fake artifact store: the metadata + the body of every version it has
    had. The real Postgres adapter keeps the body in object storage; the fake inlines it
    so tests do not need an object-store fake alongside."""

    meta: StoredArtifact
    owner: Requester
    versions: dict[int, ArtifactVersion]  # version -> row, with body loaded


@dataclass(slots=True)
class FakeArtifactRepository:
    """``ArtifactRepository`` in memory, with the Postgres adapter's rules (ADR 0029):

    - owner-only reads and writes (I-5): a stranger sees ``None`` or ``[]``, never a row;
    - every ``NewArtifact`` runs through ``check_new_artifact`` so the fake refuses the
      same bad input the Postgres CHECK constraints would (I-6 ``MaskedText`` on body and
      title, non-empty, ≤ 64 KiB);
    - versions are 1, 2, 3, … per artifact; the fake increments ``current_version`` on
      every ``create_version`` (follow-on PR in step 2b adds the method; step 2a has
      version 1 only from the initial ``create``);
    - ``list_mine`` pages newest-first with an opaque cursor (the fake uses the artifact
      id of the last item on the page; the Postgres adapter will use a ``(updated_at, id)``
      keyset).
    """

    artifacts: dict[UUID, _FakeArtifactRow] = field(default_factory=dict[UUID, "_FakeArtifactRow"])
    _own_chat: Callable[[Requester, UUID], bool] | None = None

    async def create(self, who: Requester, new: NewArtifact) -> StoredArtifact:
        check_new_artifact(new)
        if self._own_chat is not None and not self._own_chat(who, new.chat_id):
            raise LookupError("chat not found for this user")
        now = datetime.now(UTC)
        artifact_id = uuid.uuid4()
        meta = StoredArtifact(
            id=artifact_id,
            chat_id=new.chat_id,
            message_id=new.message_id,
            type=new.type,
            title=new.title,
            current_version=1,
            created_at=now,
            updated_at=now,
        )
        version = ArtifactVersion(
            artifact_id=artifact_id,
            version=1,
            size_bytes=len(new.body.value.encode("utf-8")),
            citations=new.citations,
            created_at=now,
            created_by=who.user_id,
            body=new.body,
        )
        self.artifacts[artifact_id] = _FakeArtifactRow(meta=meta, owner=who, versions={1: version})
        return meta

    async def get(
        self, who: Requester, artifact_id: UUID, *, with_body_version: int | None = None
    ) -> StoredArtifact | None:
        del with_body_version  # the body is fetched via get_version; kept for API symmetry
        row = self.artifacts.get(artifact_id)
        if row is None or row.owner != who:
            return None
        return row.meta

    async def get_version(
        self,
        who: Requester,
        artifact_id: UUID,
        version: int,
        *,
        with_body: bool = False,
    ) -> ArtifactVersion | None:
        row = self.artifacts.get(artifact_id)
        if row is None or row.owner != who:
            return None
        v = row.versions.get(version)
        if v is None:
            return None
        return v if with_body else replace(v, body=None)

    async def list_versions(self, who: Requester, artifact_id: UUID) -> list[ArtifactVersion]:
        row = self.artifacts.get(artifact_id)
        if row is None or row.owner != who:
            return []
        # Bodies are not loaded on a list call; the single-version route loads them.
        return [
            replace(row.versions[v], body=None) for v in sorted(row.versions.keys(), reverse=True)
        ]

    async def list_mine(
        self,
        who: Requester,
        *,
        limit: int = 50,
        cursor: str | None = None,
        artifact_type: str | None = None,
        q: str | None = None,
    ) -> ArtifactPage:
        clamped = max(1, min(limit, 200))
        mine = [r for r in self.artifacts.values() if r.owner == who]
        if artifact_type is not None:
            mine = [r for r in mine if r.meta.type == artifact_type]
        if q is not None and q != "":
            needle = q.casefold()
            mine = [r for r in mine if needle in r.meta.title.value.casefold()]
        mine.sort(key=lambda r: (r.meta.updated_at, r.meta.id), reverse=True)
        if cursor is not None:
            try:
                after = UUID(cursor)
            except ValueError as exc:
                raise ValueError("cursor is not a well-formed uuid") from exc
            # Drop rows up to and including the cursor row.
            kept: list[_FakeArtifactRow] = []
            seen = False
            for r in mine:
                if seen:
                    kept.append(r)
                elif r.meta.id == after:
                    seen = True
            mine = kept
        page = mine[:clamped]
        next_cursor = str(page[-1].meta.id) if len(mine) > clamped else None
        return ArtifactPage(items=tuple(r.meta for r in page), cursor=next_cursor)


# The roles with view-dashboards, as migration 0035's functions check them.
_USAGE_READERS: Final = frozenset(
    {
        "platform_admin",
        "security_admin",
        "assistant_owner",
        "knowledge_owner",
        "budget_owner",
        "auditor",
    }
)


@dataclass
class FakeMonitoringStore:
    """`MonitoringStore` over rows the test gives it, with migration 0035's role checks. The
    window is not applied: `windows` records what was asked. `owners` maps a rated message to
    its assistant's owner. Set `broken = True` for an outage."""

    totals: UsageTotals = field(default_factory=UsageTotals)
    groups: dict[UsageGroupBy, list[UsageGroup]] = field(default_factory=lambda: {})
    ratings: FeedbackTotals = field(default_factory=FeedbackTotals)
    reviews: list[FeedbackReview] = field(default_factory=lambda: [])
    owners: dict[UUID, UUID] = field(default_factory=lambda: {})
    windows: list[tuple[datetime, datetime]] = field(default_factory=lambda: [])
    broken: bool = False

    def _up(self) -> None:
        if self.broken:
            raise ConnectionError("monitoring store down")

    def _may_review(self, caller: Caller, message_id: UUID) -> bool:
        return "platform_admin" in caller.roles or (
            "assistant_owner" in caller.roles
            and caller.user_id is not None
            and self.owners.get(message_id) == caller.user_id
        )

    async def usage(self, caller: Caller, since: datetime, until: datetime) -> UsageTotals:
        self._up()
        require_aware(since)
        require_aware(until)
        self.windows.append((since, until))
        return self.totals if caller.roles & _USAGE_READERS else UsageTotals()

    async def usage_by(
        self, caller: Caller, since: datetime, until: datetime, by: UsageGroupBy
    ) -> list[UsageGroup]:
        self._up()
        self.windows.append((since, until))
        return list(self.groups.get(by, [])) if caller.roles & _USAGE_READERS else []

    async def feedback(
        self, caller: Caller, since: datetime, limit: int = 100
    ) -> tuple[FeedbackTotals, list[FeedbackReview]]:
        self._up()
        require_aware(since)
        seen = [r for r in self.reviews if self._may_review(caller, r.message_id)]
        totals = replace(self.ratings, open=sum(r.closed_at is None for r in seen))
        return (totals if seen or "platform_admin" in caller.roles else FeedbackTotals()), seen[
            :limit
        ]

    async def close_feedback(self, caller: Caller, message_id: UUID) -> bool:
        self._up()
        for i, r in enumerate(self.reviews):
            if r.message_id == message_id and self._may_review(caller, message_id):
                self.reviews[i] = replace(r, closed_at=r.closed_at or datetime.now(UTC))
                return True
        return False


@dataclass
class FakeDepartmentDirectory:
    """Implements ``DepartmentDirectory``: department codes per org, as RLS would show them."""

    by_org: dict[UUID, list[str]] = field(default_factory=dict[UUID, list[str]])

    async def codes(self, org_id: UUID) -> list[str]:
        return sorted(self.by_org.get(org_id, []))
