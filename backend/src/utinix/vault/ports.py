"""Ports Vault offers to other layers. See ADR 0006 for the retrieval rules.

Owner: Vault (Indra).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import BinaryIO, Final, Literal, Protocol, cast, get_args
from uuid import UUID

from utinix.contracts.text import MaskedText

RRF_K = 60  # reciprocal-rank fusion constant, shared by the SQL function and the fake


@dataclass(frozen=True, slots=True)
class RetrievalScope:
    """Who is asking. Built by Keystone from the verified session only (I-2), never from a body."""

    org_id: UUID
    groups: frozenset[str]


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """One fused result. `content` is masked text (I-6); there is no unmasked copy anywhere."""

    chunk_id: UUID
    document_version_id: UUID
    clause_id: UUID | None
    content: str
    score: float
    page_start: int | None = None
    page_end: int | None = None
    breadcrumb: tuple[str, ...] = ()
    # The source document, so an answer can name it (0029). ORG data, never a person.
    document_id: UUID | None = None
    title: str | None = None


class RetrievalPort(Protocol):
    """The only door to document chunks (KN-17).

    Contract, identical for the Postgres adapter and the fake:
    - a chunk is returned only if it shares a group with `scope.groups`, belongs to
      `scope.org_id`, is `effective`, and its validity contains `as_of`;
    - the filter applies to the lexical and the dense leg **before** fusion;
    - empty groups return `[]`; any storage error returns `[]` (fail closed);
    - a naive `as_of` raises `ValueError` before any query runs.
    """

    async def retrieve(
        self,
        scope: RetrievalScope,
        text: str,
        dense: Sequence[float],
        as_of: datetime,
        k: int = 20,
    ) -> list[RetrievedChunk]: ...


def require_aware(as_of: datetime) -> None:
    """Reject naive datetimes: the as-of time decides which version is in force."""
    if as_of.tzinfo is None or as_of.utcoffset() is None:
        raise ValueError("as_of must be timezone-aware")


@dataclass(frozen=True, slots=True)
class NewChunk:
    """One chunk of a version being published. `content` must already be masked (I-6)."""

    content: str
    embedding: Sequence[float]
    audience: frozenset[str]
    clause_key: str | None = None
    page_start: int | None = None  # 1-based source pages the chunk spans; None without pages
    page_end: int | None = None
    breadcrumb: tuple[str, ...] = ()  # heading path from the document root, already masked
    # Quote regions for highlighting: (page, x0, y0, x1, y1), 0..1 from the top left of the page
    # as displayed (MR-14). Empty when the source has no geometry.
    bboxes: tuple[tuple[float, float, float, float, float], ...] = ()


@dataclass(frozen=True, slots=True)
class JobCompletion:
    """The ingestion job to finish in the same transaction as a publish, and by whom."""

    job_id: UUID
    worker: str
    chunk_count: int


class ClaimLostError(Exception):
    """The worker no longer holds the job it tried to complete; nothing was published."""


class VersionChangedError(Exception):
    """The version whose chunks were to be replaced has ended or no longer holds that text."""


class ChunkRepository(Protocol):
    """The write path for Lens and Relay (runs as `utinix_worker`).

    `publish_version` is atomic: it closes the validity of the current version, its chunks and
    its clauses at `effective_from` and opens the new version from that instant, so retrieval
    never sees two current versions or none. Errors raise; writers must know they failed.
    """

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
        """`sha256` is the hash of the masked text this version was built from, if known; it
        lets an ingester see that a family already holds exactly this content.

        `effective_to` is the instant the version stops being in force (exclusive); None leaves
        it open-ended. It must be after `effective_from` (`validate_window`).

        With `complete`, the job is finished in the same transaction, so a worker whose claim
        was reaped cannot leave a version behind: it raises `ClaimLostError` and publishes
        nothing."""
        ...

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
        """Give a published version new chunks of the same text, cut or labelled better. With
        `reread` the text may be another one too: an owner had the file read again, and the
        version takes the new text's `sha256`. `title` is then the document's new title, unless
        a later version is on file: that one's title stands.

        The version keeps its id, number and period in force. Its old chunks and clauses become
        `superseded` in the same transaction: retrieval stops returning them and the rows stay,
        so an answer that cited one keeps its source.

        `VersionChangedError` when the version's period is over or (not a re-read) its text is
        not `sha256`;
        `ClaimLostError` as for a publish; `ValueError` for chunks a publish would refuse. All
        three write nothing."""
        ...


@dataclass(frozen=True, slots=True)
class JobHold:
    """The ingestion job to set `held` in the same transaction as its draft, and why: the
    doubtful tables of a digit mismatch, or none at all for a document held because its
    collection holds personal data for review (`personal_data`)."""

    job_id: UUID
    worker: str
    chunk_count: int
    findings: Sequence[HeldFinding]
    personal_data: bool = False


def check_job_hold(hold: JobHold) -> None:
    """Shared by the Postgres adapter and its fake: a personal-data hold has no findings, a
    digit-mismatch hold has 1 to `MAX_HELD_FINDINGS`."""
    if hold.personal_data:
        if hold.findings:
            raise ValueError("a personal-data hold carries no findings")
        return
    check_held_findings(hold.findings)


class HeldVersions(Protocol):
    """Where Lens keeps a document it read to the end but must not publish (runs as
    `utinix_worker`, migration 0022).

    `hold_version` writes the version, its clauses and its chunks exactly as `publish_version`
    would, but as drafts: retrieval and `version_with_content` never see a draft, and
    the version in force is not touched. The job becomes `held`, with the findings, in the
    same transaction. `HeldReview` is how an owner later accepts or rejects it.
    """

    async def hold_version(  # noqa: PLR0913 - mirrors publish_version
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
        """The draft version's id. `ClaimLostError` when the worker no longer holds the job:
        nothing is written. `ValueError` for input `publish_version` would refuse, including
        an `effective_from` that is not after the current version's start, and for findings
        `check_held_findings` refuses; `LookupError` for another organisation's document."""
        ...


MAX_BREADCRUMB_DEPTH = 16
MAX_BREADCRUMB_CHARS = 500


def _validate_pages(chunk: NewChunk) -> None:
    start, end = chunk.page_start, chunk.page_end
    if (start is not None and start < 1) or (end is not None and end < 1):
        raise ValueError("page must be 1 or more")
    if end is not None and start is not None and end < start:
        raise ValueError("page_end must not be before page_start")


MAX_BBOXES = 256


def _validate_bboxes(chunk: NewChunk) -> None:
    if len(chunk.bboxes) > MAX_BBOXES:
        raise ValueError("too many boxes on one chunk")
    for page, x0, y0, x1, y1 in chunk.bboxes:
        if page < 1 or page != int(page):
            raise ValueError("box page must be a whole number, 1 or more")
        if not all(0.0 <= v <= 1.0 for v in (x0, y0, x1, y1)):
            raise ValueError("box coordinates must be within 0..1")
        if x1 < x0 or y1 < y0:
            raise ValueError("box must not be inverted")


def _validate_breadcrumb(breadcrumb: tuple[str, ...]) -> None:
    if len(breadcrumb) > MAX_BREADCRUMB_DEPTH:
        raise ValueError("breadcrumb is too deep")
    if sum(len(segment) for segment in breadcrumb) > MAX_BREADCRUMB_CHARS:
        raise ValueError("breadcrumb is too long")
    if any("\x00" in segment for segment in breadcrumb):
        raise ValueError("breadcrumb segments must not contain NUL")


def validate_window(effective_from: datetime, effective_to: datetime | None) -> None:
    """Reject an end that is naive or not after the start; None means open-ended."""
    if effective_to is None:
        return
    require_aware(effective_to)
    if effective_to <= effective_from:
        raise ValueError("effective_to must be after effective_from")


def validate_new_chunks(chunks: Sequence[NewChunk], effective_from: datetime) -> None:
    """Reject input that would create unreachable or over-shared chunks."""
    require_aware(effective_from)
    if not chunks:
        raise ValueError("a version needs at least one chunk")
    for chunk in chunks:
        if not chunk.audience or any(not g or "," in g for g in chunk.audience):
            raise ValueError("audience must be non-empty group names without commas")
        _validate_pages(chunk)
        _validate_bboxes(chunk)
        _validate_breadcrumb(chunk.breadcrumb)


class GatewayRequestRow(Protocol):
    """What Vault stores per gateway request (AD-GW-10). Numbers, enums and an HMAC; no content.

    Structural, so `conduit.ports.GatewayRequestRecord` fits without Vault importing Conduit
    (Vault sits below Conduit). The table's columns are kept in step with it by a test.
    """

    @property
    def request_id(self) -> UUID: ...
    @property
    def started_at(self) -> datetime: ...
    @property
    def route(self) -> str: ...
    @property
    def alias(self) -> str: ...
    @property
    def model(self) -> str | None: ...
    @property
    def user_hmac(self) -> str: ...
    @property
    def department(self) -> str | None: ...
    @property
    def reserved_tokens(self) -> int: ...
    @property
    def prompt_tokens(self) -> int: ...
    @property
    def completion_tokens(self) -> int: ...
    @property
    def latency_ms(self) -> int: ...
    @property
    def first_token_ms(self) -> int | None: ...
    @property
    def outcome(self) -> str: ...
    @property
    def message_id(self) -> UUID | None: ...
    # ADR 0033 (#579): who served it, its cost at the catalogue price, LiteLLM's call id.
    @property
    def provider(self) -> str | None: ...
    @property
    def cost_inr(self) -> float | None: ...
    @property
    def litellm_call_id(self) -> str | None: ...


class GatewayRequestRepository(Protocol):
    """Conduit's `GatewayRequestSink`: appends one row per request (runs as `utinix_api`).

    Rows are append-only. A naive `started_at` raises `ValueError` before any query; storage
    errors raise, and Conduit decides what to do (it logs and keeps serving).
    """

    async def write(self, record: GatewayRequestRow) -> None: ...


class ShieldLogRow(Protocol):
    """What Vault stores per guardrail decision (AD-SF-11): codes, a score and ids; no content.

    Structural, so `shield.api.DecisionLogRow` fits without Vault importing Shield (Vault sits
    below Shield). `request_id` is the chat message id as text; the table keeps it as a uuid.
    """

    @property
    def at(self) -> datetime: ...
    @property
    def request_id(self) -> str: ...
    @property
    def stage(self) -> str: ...
    @property
    def rule(self) -> str: ...
    @property
    def action(self) -> str: ...
    @property
    def mode(self) -> str: ...
    @property
    def score(self) -> float | None: ...
    @property
    def rule_version(self) -> str: ...


class ShieldDecisionRepository(Protocol):
    """Shield's decision log (`governance.shield_decision`, I-11 keeps it 180 days in India).

    Runs as `utinix_api`. One call writes one stage's rows in one transaction: all or none.
    Rows are append-only. A naive `at` or a `request_id` that is not a uuid raises `ValueError`
    before any query; storage errors raise, and the caller decides what to do.
    """

    async def write(self, rows: Sequence[ShieldLogRow]) -> None: ...


def check_decision_rows(rows: Sequence[ShieldLogRow]) -> list[UUID]:
    """The request ids as uuids, after the checks both the adapter and the fake run."""
    ids: list[UUID] = []
    for row in rows:
        require_aware(row.at)
        try:
            ids.append(UUID(row.request_id))
        except ValueError:
            raise ValueError("decision request_id must be a uuid") from None
    return ids


class PolicyValueReader(Protocol):
    """Reads `governance.policy_value` for one org (migration 0009). Read only, by design.

    Only `governance.apply_change_request()` writes a policy value, after four-eyes approval
    (I-9), so this port has no write method. `read` returns the stored JSON value, or None when
    no ChangeRequest has set this key for this scope (a stored JSON `null` reads the same).
    Storage failures raise (`ConnectionError` for an outage); the caller denies.
    """

    async def read(self, key: str, scope: str) -> object | None: ...


GatewayRequestGroupBy = Literal["alias", "department", "outcome", "day", "hour"]
MAX_GATEWAY_PAGE: Final = 500  # rows in one page of the request log


@dataclass(frozen=True, slots=True)
class GatewayRequestEntry:
    """One request-log row as the admin console reads it (AD-GW-10). No content (I-1)."""

    request_id: UUID
    started_at: datetime
    route: str
    alias: str
    model: str | None
    user_hmac: str
    department: str | None
    reserved_tokens: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    first_token_ms: int | None
    outcome: str


@dataclass(frozen=True, slots=True)
class GatewayRequestQuery:
    """Filters for a page of the request log, newest first. `since` is inclusive, `until`
    exclusive; `after` is the (started_at, request_id) of the last row of the previous page."""

    since: datetime
    until: datetime
    alias: str | None = None
    outcome: str | None = None
    department: str | None = None
    after: tuple[datetime, UUID] | None = None
    limit: int = 50

    def __post_init__(self) -> None:
        require_aware(self.since)
        require_aware(self.until)
        if self.after is not None:
            require_aware(self.after[0])
        if not 1 <= self.limit <= MAX_GATEWAY_PAGE:
            raise ValueError(f"limit must be 1..{MAX_GATEWAY_PAGE}")


@dataclass(frozen=True, slots=True)
class GatewayRequestGroup:
    """Totals for one (group, alias) pair in a time window. `key` is the group's value (the
    alias, department, outcome, the day as YYYY-MM-DD or the hour as YYYY-MM-DDTHH, in India
    time); `None` for a request with no department. Percentiles are over the pair's rows; `None`
    when it has none. `last_started_at` is the pair's newest request."""

    key: str | None
    alias: str
    requests: int
    prompt_tokens: int
    completion_tokens: int
    p50_latency_ms: int | None
    p95_latency_ms: int | None
    p95_first_token_ms: int | None
    last_started_at: datetime | None = None


class GatewayRequestReader(Protocol):
    """Reads Conduit's request log for the admin console (runs as `utinix_api`).

    Every call runs under the caller's organisation and roles: row-level security shows the
    log only to platform admins, budget owners and auditors, and nothing to anyone else (I-5).
    Storage outages raise `ConnectionError`.
    """

    async def page(
        self, caller: Caller, query: GatewayRequestQuery
    ) -> list[GatewayRequestEntry]: ...

    async def one(self, caller: Caller, request_id: UUID) -> GatewayRequestEntry | None:
        """One row by its id; None when there is none or the caller may not see it."""
        ...

    async def totals(
        self, caller: Caller, since: datetime, until: datetime, by: GatewayRequestGroupBy
    ) -> list[GatewayRequestGroup]: ...


AuditOutcome = Literal["success", "denied", "failure"]
ActorKind = Literal["user", "service", "system"]
DetailValue = str | int | bool | None
_DETAIL_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_DETAIL_TEXT = re.compile(r"^[A-Za-z0-9_.:/-]{0,120}$")  # codes and ids: no spaces, no prose
# The same shapes as the CHECK constraints in the audit database, so the fake rejects what it does.
_ACTION = re.compile(r"^[a-z][a-z0-9_.]{1,79}$")
_OBJECT_TYPE = re.compile(r"^[a-z][a-z0-9_.]{1,63}$")
_ACTOR_HMAC = re.compile(r"^[A-Za-z0-9_=+/-]{16,128}$")


def _check_actor(actor_hmac: str | None) -> None:
    if actor_hmac is not None and not _ACTOR_HMAC.match(actor_hmac):
        raise ValueError("actor_hmac must be a keyed hash (16-128 URL-safe characters)")


@dataclass(frozen=True, slots=True)
class AuditEvent:
    """One audit event (AD-MO-05). Codes, ids and HMACs only: never content (I-1).

    `details` values must be short codes, ids, numbers or booleans; a string with spaces is
    rejected, because prose in an audit row is how user text leaks into a 180-day store.
    """

    org_id: UUID
    action: str
    object_type: str
    outcome: AuditOutcome
    actor_kind: ActorKind
    actor_hmac: str | None = None
    object_id: str | None = None
    request_id: UUID | None = None
    at: datetime | None = None  # when it happened; None = now
    details: Mapping[str, DetailValue] = field(default_factory=dict[str, DetailValue])

    def __post_init__(self) -> None:
        if (self.actor_kind == "user") != (self.actor_hmac is not None):
            raise ValueError("actor_hmac is required for users and only for users")
        _check_actor(self.actor_hmac)
        if not _ACTION.match(self.action):
            raise ValueError("action must be a dotted code, e.g. change_request.applied")
        if not _OBJECT_TYPE.match(self.object_type):
            raise ValueError("object_type must be a dotted code")
        if self.object_id is not None and len(self.object_id) > 200:
            raise ValueError("object_id is longer than 200 characters")
        if self.at is not None:
            require_aware(self.at)
        for key, value in self.details.items():
            if not _DETAIL_KEY.match(key):
                raise ValueError(f"bad audit detail key: {key!r}")
            if isinstance(value, str) and not _DETAIL_TEXT.match(value):
                raise ValueError(f"audit detail {key!r} must be a code or id, not text")


@dataclass(frozen=True, slots=True)
class ToolCall:
    """One agent tool call (CO-10). The arguments are stored only as their SHA-256."""

    org_id: UUID
    run_id: UUID
    tool: str
    args_sha256: str
    outcome: Literal["success", "denied", "failure", "timeout"]
    latency_ms: int
    actor_hmac: str | None = None
    at: datetime | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[0-9a-f]{64}", self.args_sha256):
            raise ValueError("args_sha256 must be a lowercase hex SHA-256")
        if not _ACTION.match(self.tool):
            raise ValueError("tool must be a dotted code, e.g. search.docs")
        if self.latency_ms < 0:
            raise ValueError("latency_ms must not be negative")
        _check_actor(self.actor_hmac)
        if self.at is not None:
            require_aware(self.at)


class AuditRepository(Protocol):
    """Appends to the `utinix_audit` database as `utinix_audit_writer`. Errors raise.

    Events are hash-chained per org by the database; callers cannot set the chain fields.
    """

    async def record(self, event: AuditEvent) -> None: ...

    async def record_tool_call(self, call: ToolCall) -> None: ...


@dataclass(frozen=True, slots=True)
class OutboxState:
    """Decisions not yet in the audit trail: how many, how many failed at least once, and the
    age of the oldest."""

    waiting: int
    failing: int
    oldest_seconds: float


class AuditOutbox(Protocol):
    """`audit.*` rows of `ops.outbox` on their way to `utinix_audit` (ADR 0013, I-11)."""

    async def deliver_one(self, audit: AuditRepository) -> bool | None:
        """Record the oldest due row. True when it is in the trail, False when it was refused
        and will be tried again later, None when nothing is due. An outage of either database
        raises `ConnectionError` and leaves the row as it was."""
        ...

    async def state(self) -> OutboxState: ...


@dataclass(frozen=True, slots=True)
class AuditRecord:
    """A stored audit event with its place in the org's chain, as the SIEM shipper reads it."""

    org_id: UUID
    seq: int
    at: datetime
    actor_kind: ActorKind
    actor_hmac: str | None
    action: str
    object_type: str
    object_id: str | None
    outcome: AuditOutcome
    request_id: UUID | None
    details: Mapping[str, DetailValue]
    prev_hash: str
    hash: str


@dataclass(frozen=True, slots=True)
class ChainPosition:
    """Where an org's chain ends (`head`) and how far the SIEM has been sent (`sent`)."""

    org_id: UUID
    head: int
    sent: int

    @property
    def behind(self) -> int:
        return max(self.head - self.sent, 0)


class AuditFeed(Protocol):
    """Reads `utinix_audit` in chain order for the SIEM, as `utinix_audit_shipper`. Errors raise.

    The cursor only moves forward, and the database refuses to drop a month that still holds
    rows past an org's cursor, so whatever `read_after` returns stays until it is acknowledged.
    `positions` starts an org after the rows retention removed before it had a cursor.
    """

    async def positions(self) -> Sequence[ChainPosition]: ...

    async def read_after(self, org_id: UUID, seq: int, limit: int) -> Sequence[AuditRecord]: ...

    async def acknowledge(self, org_id: UUID, seq: int) -> None: ...

    async def note_failure(self, org_id: UUID, code: str) -> None: ...


AUDIT_COUNT_CAP = 10_000


@dataclass(frozen=True, slots=True)
class AuditQuery:
    """One page of an org's audit log, newest first.

    `text` matches the action, the object type or the object id (case-insensitive substring);
    `actors` adds rows by these actor HMACs (a name search, resolved by the caller).
    """

    org_id: UUID
    since: datetime
    limit: int = 50
    before_seq: int | None = None
    text: str | None = None
    actors: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        require_aware(self.since)
        if not 1 <= self.limit <= 50_000:
            raise ValueError("limit must be 1 to 50000")
        if self.text is not None and not 1 <= len(self.text) <= 80:
            raise ValueError("text must be 1 to 80 characters")


@dataclass(frozen=True, slots=True)
class AuditPage:
    records: Sequence[AuditRecord]
    total: int  # matching rows, counted up to AUDIT_COUNT_CAP
    total_capped: bool


@dataclass(frozen=True, slots=True)
class SiemState:
    """The SIEM shipper's progress for one org, as an auditor may see it."""

    head: int
    sent: int
    sent_at: datetime | None
    failed_at: datetime | None
    last_error_code: str | None

    @property
    def behind(self) -> int:
        return max(self.head - self.sent, 0)


class AuditReader(Protocol):
    """Reads one org's audit log as `utinix_auditor` (RLS by org). Errors raise."""

    async def page(self, query: AuditQuery) -> AuditPage: ...

    async def siem_state(self, org_id: UUID) -> SiemState: ...

    async def for_request(self, org_id: UUID, request_id: UUID) -> Sequence[AuditRecord]:
        """Events for one request (or one chat message id), in chain order."""
        ...


@dataclass(frozen=True, slots=True)
class ModelCallRow:
    """One gateway request-log row, read back for a trace. Numbers, enums and codes only."""

    started_at: datetime
    alias: str
    model: str | None
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    first_token_ms: int | None
    outcome: str


@dataclass(frozen=True, slots=True)
class ShieldDecisionRow:
    at: datetime
    stage: str
    rule: str
    action: str
    mode: str


class TraceStore(Protocol):
    """Reads the request log and Shield's decision log for a trace, as `utinix_api`.

    RLS checks the caller's roles again: the request log is readable by platform admins,
    budget owners and auditors; Shield decisions by security admins and auditors. Shield's
    decisions are keyed by the chat message id (its `request_id` column holds that id).
    """

    async def calls_for_message(
        self, org_id: UUID, roles: frozenset[str], message_id: UUID
    ) -> Sequence[ModelCallRow]:
        """The calls that served one chat message, oldest first."""
        ...

    async def model_calls(
        self, org_id: UUID, roles: frozenset[str], user_hmac: str, start: datetime, end: datetime
    ) -> Sequence[ModelCallRow]:
        """One person's calls in a time window that carry no chat message id (rows from before
        migration 0023). A call that names its message is never returned here."""
        ...

    async def shield_decisions(
        self, org_id: UUID, roles: frozenset[str], message_id: UUID
    ) -> Sequence[ShieldDecisionRow]: ...


@dataclass(frozen=True, slots=True)
class StaffName:
    user_id: str
    display_name: str


class StaffDirectory(Protocol):
    """The org's people by id, for display labels only. Runs as `utinix_api` (RLS by org)."""

    async def names(self, org_id: UUID) -> Sequence[StaffName]: ...


@dataclass(frozen=True, slots=True)
class Requester:
    """Whose chats these are. Built by Keystone from the verified session only (I-2)."""

    org_id: UUID
    user_id: UUID


def require_masked(value: object, what: str) -> None:
    """Only `MaskedText` may be stored (I-6); a plain `str` is refused even from untyped code."""
    if not isinstance(value, MaskedText):
        raise TypeError(
            f"{what} must be MaskedText (masked at ingress), not {type(value).__name__}"
        )


@dataclass(frozen=True, slots=True)
class ChatSummary:
    id: UUID
    title: MaskedText | None
    pinned: bool
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class MessageRef:
    """A message's key: messages are partitioned by month, so the time is part of it."""

    id: UUID
    created_at: datetime


@dataclass(frozen=True, slots=True)
class NewCitation:
    """A verified quote (CH-32). `quote` is document text, not user text."""

    chunk_id: UUID
    document_version_id: UUID
    quote: str
    clause_id: UUID | None = None


RefusalReason = Literal[
    "not_found", "out_of_scope", "other_person_data", "blocked_input", "unsafe_output",
    "no_permission",
]  # fmt: skip


@dataclass(frozen=True, slots=True)
class AssistantReply:
    status: Literal["answered", "refused", "error"]
    text: MaskedText | None = None
    refusal_reason: RefusalReason | None = None
    citations: Sequence[NewCitation] = ()
    model: str | None = None
    latency_ms: int | None = None
    first_token_ms: int | None = None
    # Shield flagged the question as abusive, in shadow or enforced (`Verdict.flagged`, #534).
    question_flagged: bool = False

    def __post_init__(self) -> None:
        if self.text is not None:
            require_masked(self.text, "reply text")
        if (self.status == "refused") != (self.refusal_reason is not None):
            raise ValueError("a refusal needs a reason, and only a refusal has one (I-4)")


@dataclass(frozen=True, slots=True)
class StoredMessage:
    ref: MessageRef
    role: Literal["user", "assistant"]
    text: MaskedText | None
    status: str | None
    refusal_reason: str | None
    citations: tuple[NewCitation, ...]
    question_flagged: bool = False  # on a reply: leave this exchange out of the model's history


class ChatRepository(Protocol):
    """A user's own chats (CH-17/18/19). Runs as `utinix_api`; RLS keeps each user to their rows.

    Unknown or other people's chats behave as missing: `False`, `[]` or `LookupError`.
    """

    async def create(self, who: Requester, title: MaskedText | None = None) -> UUID: ...

    async def get(self, who: Requester, chat_id: UUID) -> ChatSummary | None: ...

    async def recent(self, who: Requester, limit: int = 50) -> list[ChatSummary]: ...

    async def rename(self, who: Requester, chat_id: UUID, title: MaskedText) -> bool: ...

    async def drop_title(self, who: Requester, chat_id: UUID, title: MaskedText) -> bool:
        """Leave the chat untitled if `title` is still its title (#534): the title made from a
        first message Shield then flagged goes, and one the user has typed since stays."""
        ...

    async def pin(self, who: Requester, chat_id: UUID, pinned: bool) -> bool: ...

    async def delete(self, who: Requester, chat_id: UUID) -> bool: ...


class MessageRepository(Protocol):
    """Messages, citations and thumbs (CH-25/26/32). Text is `MaskedText` only (I-6).

    Messages are append-only. An assistant reply and its citations are written in one transaction.
    """

    async def add_user_message(
        self, who: Requester, chat_id: UUID, text: MaskedText, request_id: UUID | None = None
    ) -> MessageRef: ...

    async def add_reply(
        self, who: Requester, chat_id: UUID, reply: AssistantReply, request_id: UUID | None = None
    ) -> MessageRef: ...

    async def history(
        self, who: Requester, chat_id: UUID, limit: int = 200
    ) -> list[StoredMessage]: ...

    async def find(self, who: Requester, message_id: UUID) -> StoredMessage | None: ...

    async def rate(
        self,
        who: Requester,
        message: MessageRef,
        rating: Literal["up", "down"],
        reason: str | None = None,
        comment: MaskedText | None = None,
    ) -> None: ...


# Share-chat tokens (I-10, ADR 0025). The owner creates one, anyone with the token
# can read the masked chat, the owner can revoke. The server stores only the hash.


@dataclass(frozen=True, slots=True)
class ShareView:
    """A redeemed share. `chat_id` lets the caller load messages via the chat read path;
    `created_by` is the owner's `user_id`, never their name or email (I-1). `owner_org_id`
    is kept so the redeem path can build a `Requester` that matches the chat's RLS row
    without naming the owner — the token *is* the authority (ADR 0025)."""

    chat_id: UUID
    created_by: UUID
    owner_org_id: UUID
    created_at: datetime


class ShareRepository(Protocol):
    """Share-chat tokens keyed by `sha256(token)` (I-10, ADR 0025).

    Runs as `utinix_api`; RLS keeps `create` and `revoke` to the owner's chats. `resolve`
    runs unauthenticated: the token *is* the authority. The repository never returns the
    plain token — it is given back once by `create`, kept only in the response body.
    """

    async def create(
        self,
        who: Requester,
        chat_id: UUID,
        *,
        expires_at: datetime | None = None,
    ) -> str:
        """Open a new share for a chat the caller owns. Returns the plain token (43 chars,
        256 bits of entropy from `secrets.token_urlsafe`). The stored row carries only the
        sha256 hash. Raises `LookupError` if the chat is not the caller's or does not exist
        (RLS collapses both to the same 404-shape error).
        """
        ...

    async def resolve(self, token: str) -> ShareView | None:
        """Look the token up by its sha256 hash. Returns `None` for unknown, revoked, or
        expired tokens — the three failures look the same to a caller, so a scanner cannot
        tell a live chat id from a dead one. Never raises for a bad token: a wrong-length
        or non-urlsafe string is simply not a match.
        """
        ...

    async def revoke(self, who: Requester, chat_id: UUID) -> int:
        """Revoke every live share on a chat the caller owns. Returns the number of rows
        marked revoked (0 is fine; it means nothing was live). Idempotent: a second call
        returns 0. Rows are kept for the CERT-In 180-day audit window (I-11); only
        `revoked_at` is set, the hash is not cleared.
        """
        ...


# Ingestion for Lens: the job queue, uploaded objects and knowledge intake.

IngestionStatus = Literal[
    "queued", "running", "failed", "done", "quarantined", "held", "rejected"
]  # fmt: skip
SHA256 = re.compile(r"^[0-9a-f]{64}$")
MIME = re.compile(r"^[a-z]+/[a-z0-9.+-]+$")
PrivacyClass = Literal["PUB", "ORG", "PER", "CPI", "RST"]


@dataclass(frozen=True, slots=True)
class CollectionRef:
    """A knowledge collection and who may read what is published into it (I-5)."""

    id: UUID
    name: str
    privacy_class: PrivacyClass
    audience: frozenset[str]
    # The collection holds a document in which anything was masked for an owner's review
    # instead of publishing it (`knowledge.collection.personal_data = 'hold'`, AD-KN-02).
    hold_personal_data: bool = False


@dataclass(frozen=True, slots=True)
class NewIngestionJob:
    """An accepted ingestion, before a worker claims it. No filename: `source_ext` only."""

    collection_id: UUID
    object_id: UUID
    idempotency_key: str
    request_fingerprint: str
    doc_family_id: str | None = None
    source_ext: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    max_attempts: int = 3


HeldDecision = Literal["accepted", "rejected"]
MAX_HELD_FINDINGS = 500  # migration 0022's bound; more doubtful tables than this is a refusal
_COUNT_MAX = 999_999_999
_PAGE_MAX = 999_999


@dataclass(frozen=True, slots=True)
class HeldFinding:
    """One table whose numbers two readers did not agree on: where it is, and counts.

    Numbers and one flag only. There is no field a digit, a cell or a word of the document
    could travel in (I-1); the database refuses a string anywhere in the stored form.
    """

    page: int  # 1-based
    bbox: tuple[float, float, float, float]  # left, top, right, bottom; fractions of the page
    numbers: int
    missing: int
    extra: int
    substitutions: int = 0
    unfinished: bool = False


def _whole(value: object, limit: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= limit


def check_held_findings(findings: Sequence[HeldFinding]) -> None:
    """Shared by the Postgres adapter and its fake: what `valid_held_findings` accepts."""
    if not 1 <= len(findings) <= MAX_HELD_FINDINGS:
        raise ValueError(f"a held document has 1 to {MAX_HELD_FINDINGS} findings")
    for finding in findings:
        if not _whole(finding.page, _PAGE_MAX) or finding.page < 1:
            raise ValueError("a finding's page must be a whole number, 1 or more")
        counts = (finding.numbers, finding.missing, finding.extra, finding.substitutions)
        if not all(_whole(count, _COUNT_MAX) for count in counts):
            raise ValueError("a finding's counts must be whole numbers, 0 or more")
        if cast("object", finding.unfinished) not in (True, False):
            raise ValueError("a finding's unfinished flag must be a boolean")
        box = cast("tuple[object, ...]", finding.bbox)
        if len(box) != 4 or not all(
            isinstance(v, int | float) and not isinstance(v, bool) and 0.0 <= v <= 1.0 for v in box
        ):
            raise ValueError("a finding's box must be four numbers within 0..1")


def held_findings_json(findings: Sequence[HeldFinding]) -> str:
    """The stored form: one object per finding with exactly these seven numeric keys."""
    check_held_findings(findings)
    return json.dumps(
        [
            {
                "page": finding.page,
                "bbox": [round(float(v), 6) for v in finding.bbox],
                "numbers": finding.numbers,
                "missing": finding.missing,
                "extra": finding.extra,
                "substitutions": finding.substitutions,
                "unfinished": bool(finding.unfinished),
            }
            for finding in findings
        ]
    )


def held_findings_from_json(stored: object) -> tuple[HeldFinding, ...]:
    """Findings as read back from the job row; `None` (never held) is no findings."""
    if stored is None:
        return ()
    if not isinstance(stored, list):
        raise ValueError("stored findings must be a JSON array")
    findings: list[HeldFinding] = []
    for item in cast("list[object]", stored):
        if not isinstance(item, dict):
            raise ValueError("a stored finding must be a JSON object")
        fields = cast("dict[str, object]", item)
        box = cast("list[float]", fields["bbox"])
        findings.append(
            HeldFinding(
                page=cast("int", fields["page"]),
                bbox=(float(box[0]), float(box[1]), float(box[2]), float(box[3])),
                numbers=cast("int", fields["numbers"]),
                missing=cast("int", fields["missing"]),
                extra=cast("int", fields["extra"]),
                substitutions=cast("int", fields["substitutions"]),
                unfinished=fields["unfinished"] is True,
            )
        )
    result = tuple(findings)
    check_held_findings(result)
    return result


@dataclass(frozen=True, slots=True)
class IngestionJobRow:
    """One row of `knowledge.ingestion_job`, as the queue reports it."""

    id: UUID
    collection_id: UUID | None
    object_id: UUID
    status: IngestionStatus
    attempts: int
    idempotency_key: str | None = None
    request_fingerprint: str | None = None
    doc_family_id: str | None = None
    source_ext: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    error_code: str | None = None
    failure_detail: str | None = None
    failure_retryable: bool | None = None
    chunk_count: int | None = None
    document_id: UUID | None = None
    document_version_id: UUID | None = None
    findings: tuple[HeldFinding, ...] = ()  # why the job is, or was, held; else empty
    decision: HeldDecision | None = None  # set once a knowledge owner decided a held job
    decided_at: datetime | None = None
    replaces_version: UUID | None = None  # an owner asked for this version to be read again


class IdempotencyKeyReusedError(Exception):
    """The idempotency key already names a job made from a different request (#87). The
    caller answers 409; returning the other job would silently drop this document."""


class IngestionQueue(Protocol):
    """The ingestion queue of one organisation.

    The API creates and reads jobs (`utinix_api`, as a knowledge owner); the worker claims and
    finishes them (`utinix_worker`). Finishing checks the claim: a job reaped from a lost worker
    and handed on cannot be finished twice.
    """

    async def create(self, job: NewIngestionJob) -> IngestionJobRow:
        """Insert a queued job, or return the job already holding this idempotency key when it
        was made from the same request. `IdempotencyKeyReusedError` when the stored request
        fingerprint differs, including when two such requests race."""
        ...

    async def get(self, job_id: UUID) -> IngestionJobRow | None: ...
    async def find_by_key(self, idempotency_key: str) -> IngestionJobRow | None: ...
    async def claim(self, worker: str) -> IngestionJobRow | None: ...

    async def heartbeat(self, job_id: UUID, worker: str) -> bool:
        """Keep a claimed job from being reaped. False: the claim was lost."""
        ...

    async def complete(
        self,
        job_id: UUID,
        worker: str,
        *,
        chunk_count: int,
        document_id: UUID | None,
        version_id: UUID | None,
    ) -> bool: ...

    async def fail(
        self, job_id: UUID, worker: str, *, error_code: str, detail: str | None
    ) -> IngestionStatus | None:
        """Retry later with backoff (`queued`) or give up (`failed`). None: not this worker's."""
        ...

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
        """Put a held job back in the queue after `delay` WITHOUT counting this claim as an
        attempt: it waits for something that is not a failure (a virus scan). A job older than
        `wait_limit` is failed instead, with `detail` replaced by `scan_timeout`, and that
        failure counts as an attempt, so a scan that never finishes ends in quarantine.
        None: not this worker's."""
        ...

    async def quarantine(
        self, job_id: UUID, worker: str, *, error_code: str, detail: str | None
    ) -> bool: ...

    async def quarantined(self, limit: int) -> list[IngestionJobRow]:
        """Jobs a human must look at, newest first: quarantined, or out of retries."""
        ...

    async def reap(self, stale_after: timedelta) -> int:
        """Hand jobs held by a worker that stopped heartbeating back to the queue."""
        ...


OwnerKind = Literal[
    "document_version", "message", "project", "artifact", "test_set", "export", "user_space"
]


@dataclass(frozen=True, slots=True)
class ObjectOwner:
    """The row an object belongs to; reading the object needs read access to this row."""

    kind: OwnerKind
    id: UUID


@dataclass(frozen=True, slots=True)
class PendingObject:
    """An upload waiting in quarantine for its scan verdict."""

    id: UUID
    owner_kind: OwnerKind | None
    size_bytes: int
    privacy_class: PrivacyClass = "ORG"


@dataclass(frozen=True, slots=True)
class ObjectUsage:
    """Live objects one person uploaded: what "files 38/200" in the UI counts."""

    files: int
    bytes: int


# What `put` stores: bytes, or a seekable binary file read from its start in blocks, so a large
# upload is never held in memory. The caller closes the file.
Upload = bytes | BinaryIO


class ObjectStore(Protocol):
    """Uploaded files, addressed by `storage.stored_object` id. New files land in quarantine."""

    async def put(  # noqa: PLR0913 - the row's metadata, all keyword-only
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
        """One row per owner, privacy class and content: putting the same bytes for the same
        owner again returns the same id; another owner gets its own row (and its own
        deletion), while the bytes are stored once. `display_name` is the masked file name."""
        ...

    async def get(self, object_id: UUID) -> bytes:
        """The bytes, checked against their recorded size and sha256. `LookupError` when
        unknown, `PermissionError` when the scanner blocked it (never ingest or serve those),
        `ScanPending` (a `ConnectionError`, so retryable) while the scan has no verdict yet."""
        ...


SCAN_TIMEOUT = "scan_timeout"  # the detail of a job whose object stayed unscanned too long


class ScanPending(ConnectionError):
    """The object has no scan verdict yet. Retry later; never read it before it is clean."""


ScanVerdict = Literal["clean", "blocked"]
BlockReason = Literal[
    "malware", "active_content", "encrypted", "unsupported_type", "corrupt", "too_large", "policy"
]
SCAN_ENGINE = re.compile(r"[A-Za-z0-9._:/+-]{1,64}")
CleanBucket = Literal["ut-documents", "ut-derived", "ut-user-files", "ut-artifacts"]
LINK_SECONDS_MAX = 300  # ADR 0014: a download link lives at most 5 minutes


@dataclass(frozen=True, slots=True)
class ScanResult:
    clean: bool
    engine: str  # scanner and signature version, e.g. clamav:1.4.1/27512
    reason: BlockReason | None = None


class DatabaseConfigError(RuntimeError):
    """The database answered and refused us, or a connection option is wrong. Retrying cannot
    fix it, so it is deliberately not a `ConnectionError`. The message is the kind only: the
    server's text names the user, the database and the host."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"database connection refused ({kind})")
        self.kind = kind


class ScannerUnavailableError(ConnectionError):
    """The scanner did not answer; the object stays pending and is tried again later."""


class VirusScanner(Protocol):
    """Looks at an upload's bytes before anyone may download them (ADR 0014)."""

    async def scan(self, data: bytes) -> ScanResult: ...


class ObjectLifecycle(Protocol):
    """What happens to an object after upload (ADR 0014). Same store as `ObjectStore`; what a
    caller may do comes from its database role and request-context roles, not from this API:

    - `record_verdict`: the scan job (`utinix_worker` with the `scanner` role).
    - `release`, `release_expired`: retention and deletion jobs (`utinix_worker`).
    - `set_legal_hold`: a security admin (`utinix_api` with `security_admin`).
    - `download_link`: the API, after it has checked the caller may read the owner row.
    """

    async def record_verdict(
        self,
        object_id: UUID,
        verdict: ScanVerdict,
        *,
        move_to: CleanBucket,
        engine: str,
        reason: BlockReason | None = None,
    ) -> None:
        """Clean: copy to `move_to` and leave quarantine. Blocked: stays in quarantine, with a
        `reason` (required for a block, refused for clean). `engine` names the scanner and
        signature version, e.g. `clamav:1.4/27512`. Final."""
        ...

    async def usage(self, created_by: UUID) -> ObjectUsage:
        """Count and size of the live objects this person uploaded in this organisation."""
        ...

    async def release(self, object_id: UUID) -> bool:
        """This row stops using the bytes. Deletes the bytes only when no row in any org still
        uses or holds them; returns whether it did. `PermissionError` under a legal hold."""
        ...

    async def release_expired(self, now: datetime, limit: int = 100) -> int:
        """Release up to `limit` objects whose `retention_until` has passed and that are not
        under a legal hold, oldest first; returns how many rows were released. Run it until it
        returns less than `limit` (the retention job, `utinix_worker`)."""
        ...

    async def pending(self, limit: int = 50) -> list[PendingObject]:
        """Uploads still waiting for a verdict, oldest first (the scan job, `scanner`)."""
        ...

    async def set_legal_hold(self, object_id: UUID, held: bool) -> None: ...

    async def download_link(self, object_id: UUID, seconds: int = LINK_SECONDS_MAX) -> str | None:
        """A short-lived link for clean `PUB` or `ORG` objects only. `None`: stream it instead
        (personal, consumer or restricted data, not yet clean, or a store without links)."""
        ...


class ScannerStore(ObjectLifecycle, Protocol):
    """What the scan job holds, and nothing else does: it may read an object that has no
    verdict yet. Built only by `create_scanner_store_from_env` (the `scanner` role); `ObjectStore`
    and `ManagedObjectStore`, which Lens and the API receive, have no way to reach unscanned
    bytes."""

    async def get_for_scan(self, object_id: UUID) -> bytes:
        """The bytes of an object still waiting for its verdict. Same checks as
        `ObjectStore.get` (size, sha256, blocked), but a pending object is readable.
        `PermissionError` without the `scanner` role."""
        ...


class ManagedObjectStore(ObjectStore, ObjectLifecycle, Protocol):
    """An object store that also runs the lifecycle (the SeaweedFS and local adapters)."""


class KnowledgeIntake(Protocol):
    """What an ingester needs beside `ChunkRepository` (runs as `utinix_worker`)."""

    async def collection(self, ref: str) -> CollectionRef | None:
        """A collection by id or by exact name."""
        ...

    async def family_document(self, collection_id: UUID, family: str, title: str | None) -> UUID:
        """The document a family's versions belong to, created on first use. `title` None leaves
        the title it has."""
        ...

    async def version_with_content(
        self, collection_id: UUID, family: str, sha256: str | None
    ) -> UUID | None:
        """The family's version built from exactly this content (None: from any): effective, and
        its period not over. With several, the one in force now comes before one that starts
        later. A draft never counts."""
        ...

    async def stored_chunks(self, version_id: UUID) -> list[NewChunk]:
        """A version's effective chunks in reading order, as they were published but with an
        empty `embedding` and no `clause_key`, for the ingester to compare with what it would
        write now. Answers never come from here: `RetrievalPort` is the only door for those."""
        ...

    async def object_exists(self, object_id: UUID) -> bool:
        """Whether the object is live in this organisation: stored here, not deleted and not
        blocked by the scanner. Another organisation's object is not live, the same as a
        missing one."""
        ...


def check_new_job(job: NewIngestionJob) -> None:
    """Shared by the Postgres queue and its fake, so both refuse the same input."""
    if not 1 <= len(job.idempotency_key) <= 255:  # the column's limit
        raise ValueError("idempotency_key must be 1 to 255 characters")
    if not SHA256.fullmatch(job.request_fingerprint):
        raise ValueError("request_fingerprint must be a sha256 hex digest")
    if job.source_ext is not None and not re.fullmatch(r"[a-z0-9]{1,10}", job.source_ext):
        raise ValueError("source_ext must be 1 to 10 lowercase letters or digits")
    if not 1 <= job.max_attempts <= 20:
        raise ValueError("max_attempts must be 1 to 20")


# Held ingestions: an owner's decision on a document Lens would not publish (ADR 0032).

DECIDERS: frozenset[str] = frozenset({"knowledge_owner"})
HELD_READERS: frozenset[str] = frozenset({"knowledge_owner", "platform_admin", "auditor"})
ReviewOutcome = Literal[
    "accepted", "rejected", "not_found", "not_held", "version_superseded", "window_ended",
    "self_approval",
]  # fmt: skip


class HeldReview(Protocol):
    """Held ingestion jobs, for the people who decide them (runs as `utinix_api`).

    `caller` is the verified session's (I-2): its organisation scopes every call, its roles
    are checked in SQL (I-5) and its user is recorded as the decider. Reading needs one of
    `HELD_READERS`; anyone else sees nothing. Deciding needs a `DECIDERS` role and a user:
    anyone else gets `PermissionError`. Every decision leaves an audit row in `ops.outbox` in
    the same transaction (ids and counts only).
    """

    async def held(self, caller: Caller, limit: int) -> list[IngestionJobRow]:
        """Jobs waiting for a decision, most recently held first."""
        ...

    async def get(self, caller: Caller, job_id: UUID) -> IngestionJobRow | None:
        """One job of the caller's organisation in any state, with its findings and decision."""
        ...

    async def accept(self, caller: Caller, job_id: UUID) -> ReviewOutcome:
        """The draft becomes the version in force, exactly as written; the current version
        is closed at that instant, as a publish closes it. `accepted`, or why not:
        `not_found`, `not_held`, `self_approval` (the caller started the ingestion),
        `version_superseded` (a version written after the hold is or was in force, or the
        version in force starts no earlier than this one would) or `window_ended` (the
        draft's period in force is already over). A refusal changes nothing."""
        ...

    async def reject(self, caller: Caller, job_id: UUID) -> ReviewOutcome:
        """The draft's chunks are deleted and the job is `rejected`: terminal, and not in
        `IngestionQueue.quarantined`. `rejected`, `not_found` or `not_held`."""
        ...


# Knowledge collections for the admin console (AD-KN-01/02/03): list, create and one in detail.

COLLECTION_WRITERS: frozenset[str] = frozenset({"knowledge_owner", "platform_admin"})
COLLECTION_READERS: frozenset[str] = COLLECTION_WRITERS | {"auditor"}
COLLECTION_NAME_MAX: Final = 120
COLLECTION_DESCRIPTION_MAX: Final = 500
COLLECTION_GROUPS_MAX: Final = 64
COLLECTION_DOCUMENTS_MAX: Final = 500  # rows in one collection's document list
_GROUP_NAME = re.compile(r"^[^,]{1,120}$")  # identity.user_group's own CHECK
# What a document row of a collection is. A published document is `live` (in force now),
# `scheduled` (in force later) or `retired` (no version in force); an ingestion job not yet a
# document is `processing`, `held` (ADR 0032), `quarantined` or `failed`.
CollectionDocumentState = Literal[
    "live", "scheduled", "retired", "processing", "held", "quarantined", "failed"
]  # fmt: skip


# What a collection admits and how it reads (AD-KN-02, migration 0034).
PersonalDataRule = Literal["mask", "hold"]
EffectiveFromRule = Literal["document", "upload", "per_file"]
ReadingProfile = Literal["knowledge"]
COLLECTION_MAX_FILE_BYTES: Final = 200 * 1024 * 1024  # one Vault object's cap
COLLECTION_EXTENSIONS_MAX: Final = 32
COLLECTION_PATTERNS_MAX: Final = 20
COLLECTION_PATTERN_CHARS: Final = 100
_EXTENSION = re.compile(r"^[a-z0-9]{1,10}$")
_PATTERN = re.compile(r"^[^,\x00-\x1f\x7f]+$")


@dataclass(frozen=True, slots=True)
class CollectionSettings:
    """What the wizard stores on a collection. The defaults are a collection made before the
    wizard stored anything: every type, no patterns, Vault's cap, duplicates kept, masked
    documents published, the Knowledge profile and the document's own date."""

    include_extensions: tuple[str, ...] = ()  # lower-case, no dot; empty: every type
    exclude_patterns: tuple[str, ...] = ()  # globs on the file name, case-insensitive
    max_file_bytes: int | None = None  # None: COLLECTION_MAX_FILE_BYTES
    skip_duplicates: bool = False
    personal_data: PersonalDataRule = "mask"
    reading_profile: ReadingProfile = "knowledge"
    effective_from_rule: EffectiveFromRule = "document"


def check_collection_settings(settings: CollectionSettings) -> None:
    """Shared by the Postgres adapter and its fake: what migration 0034's checks accept."""
    extensions = settings.include_extensions
    if len(extensions) > COLLECTION_EXTENSIONS_MAX or len(set(extensions)) != len(extensions):
        raise ValueError(f"at most {COLLECTION_EXTENSIONS_MAX} distinct extensions")
    if not all(_EXTENSION.fullmatch(ext) for ext in extensions):
        raise ValueError("an extension is 1 to 10 lower-case letters or digits")
    patterns = settings.exclude_patterns
    if len(patterns) > COLLECTION_PATTERNS_MAX:
        raise ValueError(f"at most {COLLECTION_PATTERNS_MAX} leave-out patterns")
    if not all(len(p) <= COLLECTION_PATTERN_CHARS and _PATTERN.fullmatch(p) for p in patterns):
        raise ValueError(
            f"a leave-out pattern is 1 to {COLLECTION_PATTERN_CHARS} characters, no comma"
        )
    size = settings.max_file_bytes
    if size is not None and not 1 <= size <= COLLECTION_MAX_FILE_BYTES:
        raise ValueError(f"the largest file is 1 to {COLLECTION_MAX_FILE_BYTES} bytes")
    if settings.personal_data not in get_args(PersonalDataRule):
        raise ValueError("unknown personal-data rule")
    if settings.reading_profile not in get_args(ReadingProfile):
        raise ValueError("unknown reading profile")
    if settings.effective_from_rule not in get_args(EffectiveFromRule):
        raise ValueError("unknown effective-date rule")


@dataclass(frozen=True, slots=True)
class CollectionSummary:
    """One collection as the list shows it. `owner_name` is "" when the owner is unknown, and
    `department_name` when it has no department."""

    id: UUID
    name: str
    privacy_class: PrivacyClass
    owner_user_id: UUID | None
    owner_name: str
    documents: int  # documents with a published (not draft) version
    last_activity: datetime  # the newest ingestion job's creation, else the collection's
    reading: bool  # an ingestion job is queued or running
    department_id: UUID | None = None
    department_name: str = ""


@dataclass(frozen=True, slots=True)
class CollectionDocumentRow:
    """One row of a collection's documents: a published document or a job not yet one."""

    name: str  # the document's title, or the upload's masked display name; "" if neither
    source_ext: str | None
    version_no: int | None
    state: CollectionDocumentState
    effective_from: date | None  # India's calendar day
    page_count: int | None
    failure_code: str | None  # the job's reason code when held, quarantined or failed
    at: datetime  # when the version or the job was made; the list is newest first


@dataclass(frozen=True, slots=True)
class CollectionDetailRow:
    summary: CollectionSummary
    description: str
    audience: tuple[str, ...]  # `default_audience`: the groups every chunk is published to
    documents: tuple[CollectionDocumentRow, ...]
    settings: CollectionSettings = CollectionSettings()


@dataclass(frozen=True, slots=True)
class NewCollection:
    """A collection to create. The creator is the caller, never a field (I-2). The knowledge
    owner is the creator unless `owner_user_id` names another user, whom the store checks is
    an active knowledge owner or platform admin of the organisation."""

    name: str
    privacy_class: PrivacyClass
    audience: tuple[str, ...]
    description: str | None = None
    department_id: UUID | None = None
    owner_user_id: UUID | None = None
    settings: CollectionSettings = CollectionSettings()


@dataclass(frozen=True, slots=True)
class GroupInfo:
    name: str
    members: int


@dataclass(frozen=True, slots=True)
class DepartmentInfo:
    id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class OwnerInfo:
    """A user who may own a collection: active, with a writer's role (`COLLECTION_WRITERS`).
    `department` is the name of the user's department, or ""."""

    id: UUID
    name: str
    department: str


@dataclass(frozen=True, slots=True)
class CollectionIntake:
    """What the API needs to admit one stored object into a collection (AD-KN-02): the
    collection's settings, the object's size and sniffed type, and whether a file with the
    same SHA-256 is already in the collection (a job that is not failed, quarantined or
    rejected)."""

    collection_id: UUID
    settings: CollectionSettings
    size_bytes: int
    media_type: str
    duplicate: bool


class CollectionNameTakenError(Exception):
    """Another collection of the organisation has this name, compared case-insensitively."""


class UnknownGroupsError(ValueError):
    """Audience groups that are not the organisation's. Carries a count, never the names (I-1)."""

    def __init__(self, missing: int) -> None:
        super().__init__(f"{missing} audience group(s) are not this organisation's")
        self.missing = missing


class UnknownDepartmentError(ValueError):
    """The department is not one of the organisation's."""


class InvalidOwnerError(ValueError):
    """The chosen owner is not an active user of the organisation with a writer's role."""


def check_new_collection(new: NewCollection) -> None:
    """Shared by the Postgres adapter and its fake, so both refuse the same input."""
    if new.name != new.name.strip() or not 1 <= len(new.name) <= COLLECTION_NAME_MAX:
        raise ValueError(f"name must be 1 to {COLLECTION_NAME_MAX} characters, trimmed")
    if new.description is not None and len(new.description) > COLLECTION_DESCRIPTION_MAX:
        raise ValueError(f"description must be at most {COLLECTION_DESCRIPTION_MAX} characters")
    if not 1 <= len(new.audience) <= COLLECTION_GROUPS_MAX:
        # An empty audience would make every ingestion into the collection fail.
        raise ValueError(f"audience must name 1 to {COLLECTION_GROUPS_MAX} groups")
    if len(set(new.audience)) != len(new.audience):
        raise ValueError("audience must not repeat a group")
    if not all(_GROUP_NAME.fullmatch(group) for group in new.audience):
        raise ValueError("an audience group name is 1 to 120 characters without a comma")
    check_collection_settings(new.settings)


class CollectionAdmin(Protocol):
    """Knowledge collections for the admin console (runs as `utinix_api`).

    `caller` is the verified session's (I-2). Every call runs under its organisation and roles,
    and row-level security decides (I-5): reading needs one of `COLLECTION_READERS`, and anyone
    else sees nothing; creating needs one of `COLLECTION_WRITERS` and a user, and anyone else
    gets `PermissionError`. Storage outages raise `ConnectionError`.
    """

    async def collections(self, caller: Caller) -> list[CollectionSummary]:
        """The organisation's active collections, newest first."""
        ...

    async def collection(self, caller: Caller, collection_id: UUID) -> CollectionDetailRow | None:
        """One collection with its documents (at most `COLLECTION_DOCUMENTS_MAX`, newest
        first); None when there is none or the caller may not see it."""
        ...

    async def create(self, caller: Caller, new: NewCollection) -> CollectionSummary:
        """Create an active collection publishing to `new.audience`, with its settings and an
        `upload` source row. Owned by `new.owner_user_id`, else the caller. Raises
        `CollectionNameTakenError`, `UnknownGroupsError` (a group the organisation does not
        have), `UnknownDepartmentError`, `InvalidOwnerError` or `PermissionError`. Leaves an
        `ops.outbox` audit row of ids and codes in the same transaction, never the name."""
        ...

    async def groups(self, caller: Caller) -> list[GroupInfo]:
        """The organisation's groups with their member counts, by name."""
        ...

    async def departments(self, caller: Caller) -> list[DepartmentInfo]:
        """The organisation's departments, by name."""
        ...

    async def owners(self, caller: Caller) -> list[OwnerInfo]:
        """The organisation's active users with a role in `COLLECTION_WRITERS` that has not
        expired, by name."""
        ...

    async def intake(
        self, caller: Caller, collection_ref: str, object_id: UUID
    ) -> CollectionIntake | None:
        """What admitting `object_id` into the active collection `collection_ref` (an id or
        an exact name) is judged on; None when either is unknown to the caller."""
        ...


# Knowledge collections an employee may read, for the chat app's Knowledge section. Visibility
# is the audience, as for retrieval (I-5): a collection whose `default_audience` overlaps the
# groups of the caller's session. Roles give no extra reach here.

KNOWLEDGE_DOCUMENTS_MAX: Final = 500  # rows in one collection's published-document list


@dataclass(frozen=True, slots=True)
class ReadableCollection:
    """An active collection the caller may read. `owner_name` is "" when the owner is unknown."""

    id: UUID
    name: str
    privacy_class: PrivacyClass
    owner_user_id: UUID | None
    owner_name: str
    documents: int  # documents with a version in force now
    updated_at: datetime  # the newest such version's creation, else the collection's


@dataclass(frozen=True, slots=True)
class PublishedReading:
    """How well a version in force was read (Read Quality), for anyone who may read it.

    Counts only: never a page number, a problem code or who accepted it; those stay with the
    owners (`ReadingReview`). `to_check` is how many concerns no owner has accepted yet, and 0
    once one has."""

    parts: int
    clean: int
    tables: int
    tables_clean: int
    to_check: int


@dataclass(frozen=True, slots=True)
class PublishedDocument:
    """A document of a readable collection, by its version in force now. `reading` is of the
    newest finished job of that version that left one (as the owners see it), else None."""

    id: UUID
    title: str
    version_no: int
    effective_from: datetime
    page_count: int | None
    published_at: datetime  # when that version was made; the list is newest first
    reading: PublishedReading | None = None


class KnowledgeReader(Protocol):
    """Readable knowledge collections and their published documents (runs as `utinix_api`).

    `caller` is the verified session's (I-2), and its `groups` decide: every call runs under the
    caller's organisation and groups, and row-level security shows a collection only when its
    audience overlaps them (I-5). A caller with no groups sees nothing (fail closed). A draft
    or superseded version is never shown. Storage outages raise `ConnectionError`.
    """

    async def collections(self, caller: Caller) -> list[ReadableCollection]:
        """The readable active collections, by name."""
        ...

    async def collection(self, caller: Caller, collection_id: UUID) -> ReadableCollection | None:
        """One readable collection; None when there is none or the caller may not read it."""
        ...

    async def documents(
        self, caller: Caller, collection_id: UUID
    ) -> list[PublishedDocument] | None:
        """The collection's documents with a version in force now, newest first (at most
        `KNOWLEDGE_DOCUMENTS_MAX`); None when the caller may not read the collection."""


UsageGroupBy = Literal["day", "department", "assistant"]


@dataclass(frozen=True, slots=True)
class UsageTotals:
    """Counts for one window. `weekly_people` are active staff who asked in its last 7 days."""

    questions: int = 0
    people: int = 0
    weekly_people: int = 0
    staff: int = 0
    up: int = 0
    down: int = 0


@dataclass(frozen=True, slots=True)
class UsageGroup:
    """Counts for one day (`key` YYYY-MM-DD, India time), department or assistant. `key` is None
    for people with no department and for chats with no assistant, and `other` for the departments
    too small to show on their own."""

    key: str | None
    name: str | None
    questions: int
    people: int
    up: int
    down: int


@dataclass(frozen=True, slots=True)
class FeedbackTotals:
    up: int = 0
    down: int = 0
    open: int = 0
    median_close_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class FeedbackReview:
    """A thumbs-down to review. `comment` was masked when it was given (I-6)."""

    message_id: UUID
    assistant: str | None
    reason: str | None
    comment: str | None
    person: str | None
    created_at: datetime
    closed_at: datetime | None


class MonitoringStore(Protocol):
    """Usage totals and feedback review for Monitoring & audit (runs as `utinix_api`).

    Every call runs under the caller's organisation and roles, and the database checks them
    (I-5). Totals are for the roles that view dashboards; anyone else gets zeros and no groups.
    Feedback is for platform admins, and for an assistant's owner about that assistant; anyone
    else sees none. Storage outages raise `ConnectionError`.
    """

    async def usage(self, caller: Caller, since: datetime, until: datetime) -> UsageTotals: ...

    async def usage_by(
        self, caller: Caller, since: datetime, until: datetime, by: UsageGroupBy
    ) -> list[UsageGroup]:
        """Days in order; departments and assistants by most questions first. Departments where
        fewer than 5 people asked are added up as one row, or left out if that is under 5 too."""
        ...

    async def feedback(
        self, caller: Caller, since: datetime, limit: int = 100
    ) -> tuple[FeedbackTotals, list[FeedbackReview]]:
        """Ratings since `since`; every open review first, then those closed since then."""
        ...

    async def close_feedback(self, caller: Caller, message_id: UUID) -> bool:
        """Close the review of the rating on this message. False when there is none the caller
        may close; closing twice is fine. A new rating by the person opens it again."""
        ...


# Read Quality: how well each file was read (migration 0036, docs/lens/read-quality.md).

ReadingKind = Literal["typed", "scanned", "spreadsheet", "document"]
ReadingProblem = Literal[
    "not_read", "script_not_read", "unsure", "table_numbers", "table_unchecked", "picture_not_read"
]
READING_OWNERS: frozenset[str] = frozenset({"knowledge_owner", "platform_admin"})
MAX_READING_CONCERNS = 500  # migration 0036's bound
RereadOutcome = Literal["queued", "not_found", "busy", "version_ended"]


@dataclass(frozen=True, slots=True)
class ReadingConcern:
    page: int | None  # None when the file has no pages to name
    problem: ReadingProblem


@dataclass(frozen=True, slots=True)
class Reading:
    """How well one file was read. Counts, page numbers and codes; the database refuses any
    other text in the stored form (I-1)."""

    kind: ReadingKind
    pages: int | None
    parts: int
    clean: int
    tables: int = 0
    tables_clean: int = 0
    scripts: tuple[str, ...] = ()
    concerns: tuple[ReadingConcern, ...] = ()


class ReadingStore(Protocol):
    """Where the Lens worker keeps each job's reading (runs as `utinix_worker`)."""

    async def save(self, job_id: UUID, reading: Reading) -> None:
        """Keep a job's reading; saving again replaces it and clears an acceptance."""
        ...


@dataclass(frozen=True, slots=True)
class CollectionReading:
    """One active collection and the readings of its documents, added up."""

    id: UUID
    name: str
    documents: int
    parts: int
    clean: int
    tables: int
    tables_clean: int
    to_check: int  # documents with a concern nobody has accepted


@dataclass(frozen=True, slots=True)
class DocumentReading:
    """One document of a collection: its newest job, and how what people search was read.

    While the document is `in_force`, `reading` is of the last job that filled the version people
    search, and None when that job left none: never of a file that was refused or is not in force
    yet. Otherwise it is of the newest job that has one. `reading_job` is that job, the one to
    accept."""

    job: IngestionJobRow
    title: str | None  # None when nothing was ever stored for it
    file_name: str | None  # masked at upload (I-6); of the newest job's file
    version_no: int | None  # of the version in force
    in_force: bool
    reading: Reading | None = None
    reading_job: UUID | None = None
    accepted_at: datetime | None = None


class ReadingReview(Protocol):
    """Readings, for the people who answer them (runs as `utinix_api`).

    `caller` is the verified session's (I-2). Reading needs one of `HELD_READERS`: anyone else
    sees nothing. Answering needs a `READING_OWNERS` role and a user, else `PermissionError`.
    Both are checked in SQL (I-5), and each answer leaves an audit row."""

    async def collections(self, caller: Caller) -> list[CollectionReading]: ...

    async def documents(
        self, caller: Caller, collection_id: UUID, limit: int
    ) -> list[DocumentReading] | None:
        """The collection's documents, last ingested first; None for a collection the caller
        cannot see."""
        ...

    async def accept(self, caller: Caller, job_id: UUID) -> bool:
        """Mark a job's reading as looked at. False when there is no such reading."""
        ...

    async def reread(self, caller: Caller, job_id: UUID) -> tuple[RereadOutcome, UUID | None]:
        """Queue the job's file to be read again, with the new job's id when `queued`. What
        people search is replaced only if the new reading succeeds."""
        ...


# Files sent in for a knowledge collection (ADR 0042): anyone who can open the collection may
# send one, and a knowledge owner who is not the sender decides. Until then it is no document.

SUGGESTIONS_WAITING_MAX: Final = 20  # files one person may have waiting at once
SUGGESTIONS_SHOWN_MAX: Final = 500
SUGGESTION_REASON_MAX: Final = 500  # characters
SUGGESTION_REJECTED_SHOWN = timedelta(days=30)  # how long the sender is told of a refusal

SuggestionOutcome = Literal[
    "approved", "rejected", "not_found", "already_decided", "self_approval", "blocked"
]  # fmt: skip


class TooManySuggestionsError(ValueError):
    """The caller already has `SUGGESTIONS_WAITING_MAX` files waiting for an owner."""


class BlockedFileError(ValueError):
    """The virus scanner blocked these bytes."""


@dataclass(frozen=True, slots=True)
class NewSuggestion:
    """`object_id` is a file this server has just stored for the caller, never one a request
    named. `doc_family_id`, `source_ext` and `max_attempts` go into the ingestion job as they are
    when it is approved."""

    collection_id: UUID
    object_id: UUID
    doc_family_id: str
    source_ext: str | None
    file_name: MaskedText
    reason: MaskedText | None
    max_attempts: int


@dataclass(frozen=True, slots=True)
class Suggestion:
    id: UUID
    collection_id: UUID
    object_id: UUID
    file_name: str
    source_ext: str | None
    reason: str | None
    sent_by: UUID
    sent_by_name: str  # "" when unknown
    sent_at: datetime
    status: Literal["waiting", "rejected"]
    mine: bool  # the caller sent it, so the caller cannot decide it
    # The same name is in force, being read or waiting too: the last one approved is the one
    # people find.
    replaces: bool


class KnowledgeSuggestions(Protocol):
    """Files waiting for a knowledge owner (runs as `utinix_api`).

    `caller` is the verified session's (I-2). A collection counts only when its audience shares
    a group with the caller; one they cannot open looks like none (I-5). Every write leaves an
    audit row in `ops.outbox` in the same transaction (ids and codes only).
    """

    async def suggest(self, caller: Caller, new: NewSuggestion) -> UUID | None:
        """The waiting suggestion's id; the same file sent again gives the same id. None when
        the caller cannot open the collection or the file is unknown. Raises
        `TooManySuggestionsError` or `BlockedFileError`."""
        ...

    async def waiting(self, caller: Caller) -> int:
        """How many files the caller has waiting in active collections, to refuse one more
        before it is stored."""
        ...

    async def visible(self, caller: Caller, collection_id: UUID | None = None) -> list[Suggestion]:
        """What waits, oldest first: the caller's own, and everyone's for a knowledge owner. The
        caller's own refused in the last `SUGGESTION_REJECTED_SHOWN` are listed too."""
        ...

    async def one(
        self, caller: Caller, collection_id: UUID, suggestion_id: UUID
    ) -> Suggestion | None:
        """One that `visible` would show, however many there are."""
        ...

    async def decide(
        self,
        caller: Caller,
        collection_id: UUID,
        suggestion_id: UUID,
        *,
        approve: bool,
        effective_from: date | None = None,
    ) -> SuggestionOutcome:
        """Approving queues the file for Lens in the same transaction, in force from
        `effective_from` when the collection sets one. `PermissionError` for anyone but a
        knowledge owner; `self_approval` for the sender; `blocked` for a file the virus scanner
        stopped, which can only be refused. A refusal changes nothing."""
        ...


# Chat-attached documents: per-chat, per-user docs for ADR 0023. Admin-curated collections
# (through CollectionRef / IngestionQueue above) stay the source of shared policy content;
# attachments here live only in the one chat and only for its owner (I-5).

AttachmentKind = Literal["pdf", "docx", "txt", "json"]
AttachmentStatus = Literal["pending", "ingesting", "ready", "failed", "quarantined"]

ATTACHMENT_MIME: Mapping[AttachmentKind, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "json": "application/json",
}

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # 20 MiB per file; the API enforces this at upload
MAX_CHAT_ATTACHMENT_BYTES = 50 * 1024 * 1024  # 50 MiB per chat across all attachments


@dataclass(frozen=True, slots=True)
class NewAttachment:
    """A file the API has accepted and stored (object bytes already in `ObjectStore`), but
    Lens has not yet ingested. The API writes this; Lens advances the row after extraction."""

    chat_id: UUID
    filename: MaskedText  # masked at ingress (I-6); only masked titles reach storage (I-1)
    kind: AttachmentKind
    mime: str
    size_bytes: int
    sha256: str  # hex digest of the stored bytes; also the idempotency key within one chat
    object_id: UUID  # points at `storage.stored_object`


@dataclass(frozen=True, slots=True)
class StoredAttachment:
    """One row of `conversation.attachment`, as a reader sees it."""

    id: UUID
    chat_id: UUID
    filename: MaskedText
    kind: AttachmentKind
    mime: str
    size_bytes: int
    sha256: str
    object_id: UUID
    status: AttachmentStatus
    chunk_count: int | None  # set when `status == "ready"`
    error_code: str | None  # set when `status in {"failed", "quarantined"}`
    created_at: datetime
    updated_at: datetime


class AttachmentRepository(Protocol):
    """Per-chat attachment rows (CH-attach, ADR 0023).

    The API (`utinix_api`) creates and reads rows; the Lens worker (`utinix_worker`) advances
    the status. Unknown or other people's rows behave as missing: `None`, `[]` or `False`
    (I-5, fail closed).

    Idempotency is per chat and per sha256: re-uploading the same bytes into the same chat
    returns the existing row rather than creating a new one, so a dropped network retry does
    not double-ingest a 20 MiB PDF.
    """

    async def create(self, who: Requester, new: NewAttachment) -> StoredAttachment:
        """Insert a `pending` row, or return the existing row with the same `(chat_id, sha256)`.

        Raises `LookupError` when the chat is not this user's: the API maps that to 404
        exactly like every other chat read, so cross-user existence is not revealed."""
        ...

    async def get(
        self, who: Requester, chat_id: UUID, attachment_id: UUID
    ) -> StoredAttachment | None: ...

    async def list_for_chat(self, who: Requester, chat_id: UUID) -> list[StoredAttachment]:
        """Attachments in `(created_at, id)` order. Deleted chats return `[]`."""
        ...

    async def chat_total_bytes(self, who: Requester, chat_id: UUID) -> int:
        """Sum of `size_bytes` across non-deleted attachments. The API uses this to enforce
        `MAX_CHAT_ATTACHMENT_BYTES` before accepting the next upload."""
        ...

    async def mark_ingesting(self, worker: str, attachment_id: UUID) -> bool:
        """`pending` → `ingesting` for the worker that claims it. False: not `pending` any
        more (another worker got it, or the row was deleted)."""
        ...

    async def mark_ready(self, worker: str, attachment_id: UUID, *, chunk_count: int) -> bool:
        """`ingesting` → `ready` and records how many chunks landed. False: the claim was
        lost (reaped or already finished)."""
        ...

    async def mark_failed(
        self, worker: str, attachment_id: UUID, *, error_code: str, detail: str | None = None
    ) -> bool:
        """`ingesting` → `failed`. `detail` is codes-only (no prose, I-1)."""
        ...

    async def mark_quarantined(
        self, worker: str, attachment_id: UUID, *, error_code: str, detail: str | None = None
    ) -> bool:
        """`pending` or `ingesting` → `quarantined`. Shield's upload scan is the usual caller.
        Quarantined rows stay visible to the owner (so they can see what was refused) but
        never feed retrieval."""
        ...

    async def delete(self, who: Requester, chat_id: UUID, attachment_id: UUID) -> bool:
        """Owner-delete. Cascades to the attachment's chunks (step 2's Postgres schema) and
        to the object-store row (lifecycle job). False: not this user's row."""
        ...


def check_new_attachment(new: NewAttachment) -> None:
    """Shared by the Postgres repository and its fake, so both refuse the same input."""
    require_masked(new.filename, "attachment filename")
    if new.kind not in ATTACHMENT_MIME:
        raise ValueError(f"kind must be one of {sorted(ATTACHMENT_MIME)}")
    if new.mime != ATTACHMENT_MIME[new.kind]:
        # The API and the fake agree on the kind→MIME map, so a mismatch can only come from
        # a misconfigured caller; fail closed rather than silently correct it.
        raise ValueError(f"mime {new.mime!r} does not match kind {new.kind!r}")
    if not MIME.fullmatch(new.mime):
        raise ValueError("mime does not match the storage regex")
    if not SHA256.fullmatch(new.sha256):
        raise ValueError("sha256 must be a sha256 hex digest")
    if not 0 < new.size_bytes <= MAX_ATTACHMENT_BYTES:
        raise ValueError(f"size_bytes must be in (0, {MAX_ATTACHMENT_BYTES}]")


# The Lens file flow (UTINIX_FILE_FLOW=lens, migration 0027): what Lens read from a chat file,
# so the next answer in that chat can quote it. Only the chat's owner can search it (I-5).

CHAT_FILE_SEARCH_MAX = 50  # the search function's own cap on k


@dataclass(frozen=True, slots=True)
class UploadedFile:
    """A file this person uploaded (`POST /api/v1/uploads`), as attaching it to a chat needs."""

    object_id: UUID
    sha256: str
    size_bytes: int
    mime: str
    display_name: MaskedText  # masked at upload (I-6)
    blocked: bool  # the scanner refused it: never attach it


@dataclass(frozen=True, slots=True)
class ClaimedChatFile:
    """A chat file one worker now holds. No filename and no user: the worker needs neither."""

    attachment_id: UUID
    object_id: UUID
    kind: AttachmentKind
    mime: str
    created_at: datetime  # when it was attached: the start of "time until usable"


@dataclass(frozen=True, slots=True)
class ChatFileChunk:
    """One chunk Lens read from a chat file. Its text and breadcrumb are already masked."""

    ordinal: int
    content: str
    breadcrumb: tuple[str, ...]
    page: int | None
    embedding: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class ChatFileHit:
    """A chunk of the caller's own chat file that matched a question."""

    chunk_id: UUID
    attachment_id: UUID
    filename: MaskedText
    content: str
    page: int | None
    breadcrumb: tuple[str, ...]
    score: float


@dataclass(frozen=True, slots=True)
class ChatFileOutline:
    """A chat's ready files at a glance, for a question about "this file".

    `ready`: at least one ready, live file of the chat has a chunk. `chunks`: every chunk of those
    files in document order (first attached file first, then by ordinal) when they hold at most
    the asked number together, else empty. A chunk here was not ranked, so its `score` is 0.
    """

    ready: bool
    chunks: tuple[ChatFileHit, ...]


class ChatFileStore(Protocol):
    """Chunks of chat files (migration 0027).

    The API (`utinix_api`) finds a person's upload and searches their own chat's files; row
    level security decides what it sees, so another person's chat gives `[]` (I-5). The Lens
    worker (`utinix_worker`, one organisation) claims, stores, releases and reaps through
    functions that check its claim; it never reads a chunk back.
    """

    async def uploaded_file(self, who: Requester, object_id: UUID) -> UploadedFile | None:
        """The upload, if `who` made it in their organisation and it is not deleted."""
        ...

    async def search(
        self, who: Requester, chat_id: UUID, query: str, dense: Sequence[float], k: int = 10
    ) -> list[ChatFileHit]:
        """Keyword and vector search over the chat's ready files, best first."""
        ...

    async def outline(self, who: Requester, chat_id: UUID, limit: int) -> ChatFileOutline:
        """Whether the chat has a ready file, and all its chunks in order if at most `limit`."""
        ...

    async def claim_next(self, worker: str) -> ClaimedChatFile | None:
        """The oldest pending file whose scan has a verdict, now `ingesting` for `worker`."""
        ...

    async def store_chunks(
        self, worker: str, attachment_id: UUID, chunks: Sequence[ChatFileChunk]
    ) -> bool:
        """Replace the file's chunks. False: `worker` does not hold it any more."""
        ...

    async def release(self, worker: str, attachment_id: UUID) -> bool:
        """Back to `pending`, chunks dropped (a service the read needs is down)."""
        ...

    async def reap(self, older_than: timedelta) -> int:
        """Claims older than `older_than` go back to `pending`; how many did."""
        ...


MAX_CHAT_FILE_CHUNKS = 2000  # per chat file; a longer file is refused as too_large


def check_chat_file_chunks(chunks: Sequence[ChatFileChunk]) -> None:
    """Shared by the Postgres store and its fake, so both refuse the same input."""
    if len(chunks) > MAX_CHAT_FILE_CHUNKS:
        raise ValueError(f"a chat file has at most {MAX_CHAT_FILE_CHUNKS} chunks")
    for chunk in chunks:
        if chunk.ordinal < 0 or not chunk.content or len(chunk.content) > 20000:
            raise ValueError("chunk ordinal or content out of range")
        if len(chunk.embedding) != 1024:
            raise ValueError("embedding must have 1024 dimensions")
        if chunk.page is not None and chunk.page < 1:
            raise ValueError("page starts at 1")


# Sessions for Keystone: the server side of the BFF cookie (migration 0014).


@dataclass(frozen=True, slots=True)
class SignIn:
    """A verified sign-in, from the identity provider's ID token. Hashes only, never tokens."""

    org_id: UUID
    subject: str
    display_name: str
    email: str | None
    groups: frozenset[str]
    session_hash: bytes
    csrf_hash: bytes
    expires_at: datetime
    idle_timeout: timedelta

    def __post_init__(self) -> None:
        require_aware(self.expires_at)
        if len(self.session_hash) != 32 or len(self.csrf_hash) != 32:  # sha256
            raise ValueError("session and CSRF hashes must be sha256 digests")
        if not 1 <= len(self.subject) <= 255:
            raise ValueError("subject must be 1 to 255 characters")
        if self.idle_timeout <= timedelta(0):
            raise ValueError("idle_timeout must be positive")


@dataclass(frozen=True, slots=True)
class SessionRecord:
    """The verified caller behind a live session."""

    org_id: UUID
    user_id: UUID
    subject: str
    display_name: str
    department: str | None
    groups: frozenset[str]
    roles: frozenset[str]
    csrf_hash: bytes
    expires_at: datetime


class SessionStore(Protocol):
    """Sessions in `identity.session`, only through the functions of migrations 0014, 0031 and 0032
    (`utinix_api`). The last three are what Keystone's directory sync job needs (#83)."""

    async def sign_in(self, sign_in: SignIn) -> UUID | None:
        """Sync the user and their directory groups, open a session. None: user not active.

        A group starting with `/` is a full path and matches `external_id`; a bare one matches
        the group's name, until Keystone sends paths. Unknown groups map to nothing."""
        ...

    async def resolve(self, session_hash: bytes) -> SessionRecord | None:
        """The live session for this hash (moves its idle clock), or None."""
        ...

    async def end(self, session_hash: bytes) -> bool: ...

    async def live_subjects(self, org_id: UUID) -> frozenset[str]:
        """Subjects with at least one session that has not expired or gone idle."""
        ...

    async def sync_groups(self, org_id: UUID, subject: str, groups: frozenset[str]) -> None:
        """Make the user's directory groups exactly `groups`, by full path. Unknown paths and
        bare names map to nothing; an unknown user is ignored; local groups stay."""
        ...

    async def end_user_sessions(self, org_id: UUID, subject: str) -> int:
        """End every session of this user, and say how many. Their status is not changed."""
        ...


# Connector connections and their OAuth tokens (migrations 0016 and 0017, issue #178).

ConnectorKind = Literal["mcp", "oauth_api", "portal"]
ConnectionStatus = Literal["connected", "expired", "error", "revoked"]
CONNECTOR_SLUG = re.compile(r"^[a-z][a-z0-9-]{1,62}$")


class Secret:
    """A credential value. It never prints, never compares by value and never pickles (I-1)."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not value:
            raise ValueError("a secret cannot be empty")
        self._value = value

    def reveal(self) -> str:
        """The value, for the one outbound call that needs it. Never log the result."""
        return self._value

    def __repr__(self) -> str:
        return "Secret(****)"

    __str__ = __repr__

    def __reduce__(self) -> str:
        raise TypeError("a Secret cannot be pickled")


class DepartmentDirectory(Protocol):
    """The org's department codes, for the LiteLLM team sync (#577). RLS limits it to the org."""

    async def codes(self, org_id: UUID) -> list[str]: ...


@dataclass(frozen=True, slots=True)
class Caller:
    """Who is acting, from the verified session only (I-2). A worker has no user."""

    org_id: UUID
    user_id: UUID | None
    roles: frozenset[str] = frozenset()
    groups: frozenset[str] = frozenset()  # directory groups in the session (file shares)


@dataclass(frozen=True, slots=True)
class OAuthTokens:
    access_token: Secret
    refresh_token: Secret | None = None
    expires_at: datetime | None = None
    scopes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.expires_at is not None:
            require_aware(self.expires_at)


@dataclass(frozen=True, slots=True)
class ConnectionInfo:
    """A connection without its tokens: what lists and admin pages show."""

    id: UUID
    connector_id: UUID
    owner_user_id: UUID | None  # None: shared by the organisation
    status: ConnectionStatus
    token_epoch: int
    access_expires_at: datetime | None
    scopes: tuple[str, ...]
    connected_at: datetime


@dataclass(frozen=True, slots=True)
class ConnectionTokens:
    """Tokens as of `epoch`. Pass the epoch back to `refresh`; a newer epoch means revoked."""

    connection_id: UUID
    epoch: int
    tokens: OAuthTokens


class TokenUnavailableError(Exception):
    """Stored tokens could not be opened (wrong key, tampered row). Fail closed; never retry."""


class ConnectionStore(Protocol):
    """Connectors and connections in `integration.*`, tokens sealed with the org's data key.

    Every call re-reads the row: nothing caches a token, so a revoke takes effect on the next
    call (fail closed). Visibility follows the table's RLS: own org; a personal connection is
    its owner's and platform/security admins'; a shared one is the org's.
    """

    async def add_connector(
        self, caller: Caller, slug: str, display_name: str, kind: ConnectorKind
    ) -> UUID:
        """Platform admins only."""
        ...

    async def connect(
        self, caller: Caller, connector_id: UUID, tokens: OAuthTokens, *, shared: bool = False
    ) -> ConnectionInfo:
        """Store tokens for the caller (or the org when `shared`, platform admins only). An
        existing live connection is reconnected: new tokens under a newer epoch."""
        ...

    async def get(self, caller: Caller, connection_id: UUID) -> ConnectionInfo | None: ...

    async def list_connections(self, caller: Caller) -> list[ConnectionInfo]: ...

    async def tokens(self, caller: Caller, connection_id: UUID) -> ConnectionTokens | None:
        """Current tokens, or None when revoked, not visible, or the connector is off."""
        ...

    async def refresh(
        self, caller: Caller, connection_id: UUID, *, epoch: int, tokens: OAuthTokens
    ) -> bool:
        """Replace the tokens only if the epoch is still `epoch` (False: revoked meanwhile)."""
        ...

    async def revoke(self, caller: Caller, connection_id: UUID) -> bool:
        """Wipe both tokens and move the epoch forward. False: not visible or already revoked."""
        ...


# --- connector tool policy (#268) -------------------------------------------------------------

ToolPolicy = Literal["always", "ask", "blocked", "blockedByAdmin"]
PersonalToolPolicy = Literal["always", "ask", "blocked"]
TOOL_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$")


POLICY_ADMINS: Final = frozenset(
    {"platform_admin", "security_admin", "assistant_owner", "knowledge_owner"}
)
MAX_POLICY_BYTES: Final = 128 * 1024  # one policy value, as JSON
_POLICY_KEY = re.compile(r"[a-z][a-z0-9_.]{1,119}")
_POLICY_SCOPE = re.compile(r"[a-z][a-z0-9_:.-]{0,119}")
_JSON_NUL = re.compile(r"(?<!\\)(?:\\\\)*\\u0000")  # Postgres cannot store it


class PolicyChangeStale(Exception):
    """The value changed after this change was written: start again from version `live`."""

    def __init__(self, live: int) -> None:
        super().__init__(f"the live version is {live}")
        self.live = live


@dataclass(frozen=True, slots=True)
class PolicyVersion:
    """One applied version of a policy value. Versions start at 1 and go up by one."""

    value: object
    version: int
    change_id: UUID
    applied_at: datetime


@dataclass(frozen=True, slots=True)
class PolicyChange:
    """An open change waiting for a second admin. `stale` once another was applied first."""

    id: UUID
    key: str
    scope: str
    value: object
    base_version: int
    proposer_id: UUID
    reason: str
    approver_role: str
    created_at: datetime
    expires_at: datetime
    stale: bool = False

    def check_approver(self, caller: Caller) -> None:
        """PermissionError for the proposer (I-9) or without the role asked for."""
        if caller.user_id is None or caller.user_id == self.proposer_id:
            raise PermissionError("the proposer cannot approve (I-9)")
        if self.approver_role not in caller.roles:
            raise PermissionError(f"needs the {self.approver_role} role")


@dataclass(frozen=True, slots=True)
class AppliedPolicyChange:
    live: PolicyVersion
    proposer_id: UUID


def check_policy_change(
    caller: Caller, key: str, scope: str, reason: str, approver_role: str
) -> None:
    """What the store and the fake refuse before a change is stored."""
    if caller.user_id is None or not caller.roles & POLICY_ADMINS:
        raise PermissionError("only an admin proposes a policy change")
    if not _POLICY_KEY.fullmatch(key) or not _POLICY_SCOPE.fullmatch(scope):
        raise ValueError("bad policy key or scope")
    if approver_role not in POLICY_ADMINS:
        raise ValueError("no such approver role")
    if not 1 <= len(reason) <= 2000 or "\x00" in reason:
        raise ValueError("a reason has 1 to 2000 characters")


def policy_change_body(value: object) -> str:
    """`value` as the JSON that is stored. ValueError (never naming the value, I-1) when it is
    not JSON, is too large, or holds text Postgres cannot store."""
    try:
        body = json.dumps(value, ensure_ascii=False, allow_nan=False)
        size = len(body.encode())
    except (TypeError, ValueError):
        raise ValueError("a policy value is plain JSON") from None
    if size > MAX_POLICY_BYTES or _JSON_NUL.search(body):
        raise ValueError("a policy value is at most 128 KiB, without NUL characters")
    return body


class PolicyChanges(Protocol):
    """Four-eyes changes to a policy value in `governance` (migration 0009, I-9, #779).

    One admin proposes the whole new value, another approves it, and it is live as the next
    version. The database holds the rule too. For Shield's custom patterns the key is
    `shield.custom_patterns` and the value the whole set, whose own `version` is `base_version`
    plus one; validate it first, Vault does not know its shape. The value is never logged or
    audited (I-1). An outage raises `ConnectionError`.
    """

    async def current(self, org_id: UUID, key: str, scope: str = "org") -> PolicyVersion | None:
        """The live version, or None. Needs no person: the API reads it at start-up, and again
        to notice a change that another process approved."""
        ...

    async def propose(  # noqa: PLR0913 - keyword-only: one change request
        self, caller: Caller, key: str, value: object, *, base_version: int, reason: str,
        approver_role: str, scope: str = "org",
    ) -> PolicyChange:  # fmt: skip
        """Store a change for 7 days. `base_version` is the version it was edited from, 0 when
        none is live; `PolicyChangeStale` when that is no longer the live one."""
        ...

    async def waiting(self, caller: Caller, key: str, scope: str = "org") -> Sequence[PolicyChange]:
        """Open changes, oldest first. Empty for anyone but an admin or auditor."""
        ...

    async def approve(self, caller: Caller, change_id: UUID) -> AppliedPolicyChange:
        """Approve and apply in one transaction. PermissionError for the proposer or without the
        role; LookupError when it is not open or not visible; `PolicyChangeStale` when another
        change was applied first."""
        ...

    async def reject(self, caller: Caller, change_id: UUID) -> None:
        """Refuse a change, or take back your own. Same errors as `approve`."""
        ...

    async def history(
        self, caller: Caller, key: str, scope: str = "org", limit: int = 5
    ) -> Sequence[PolicyVersion]:
        """The last versions, newest first. To roll back, propose an older value again."""
        ...


class ToolPolicyStore(Protocol):
    """Per-tool policy for connector tools in `integration.tool_policy` (migration 0018).

    Two layers: each person's own setting (`always`, `ask`, `blocked`) and an org-wide
    `blockedByAdmin` that platform and security admins set and nobody can override. Reads
    return the *effective* policy for the caller; Conduit's gate denies on None (fail closed).
    Visibility follows the table's RLS: a person sees only their own settings and the org's
    blocks; a worker (no user) sees only the org's blocks.
    """

    async def policy(self, caller: Caller, connector_id: UUID, tool: str) -> ToolPolicy | None:
        """`blockedByAdmin` when the connector is switched off or the org blocked the tool;
        else the caller's own setting; None when nothing is set or the connector is not
        visible in the caller's organisation."""
        ...

    async def policies(self, caller: Caller, connector_id: UUID) -> dict[str, ToolPolicy]:
        """The effective policy of every tool that has a setting, for the connector screen."""
        ...

    async def set_policy(
        self, caller: Caller, connector_id: UUID, tool: str, policy: PersonalToolPolicy
    ) -> None:
        """The caller's own setting. ValueError for a bad tool key or an unknown or switched
        off connector; PermissionError for a worker (no person to set it for)."""
        ...

    async def clear_policy(self, caller: Caller, connector_id: UUID, tool: str) -> bool:
        """Remove the caller's own setting. False when there was none."""
        ...

    async def block_for_org(self, caller: Caller, connector_id: UUID, tool: str) -> None:
        """Platform and security admins: block the tool for everyone (idempotent).
        PermissionError for anyone else; ValueError as for `set_policy`."""
        ...

    async def unblock_for_org(self, caller: Caller, connector_id: UUID, tool: str) -> bool:
        """Platform and security admins: lift an org-wide block. False when there was none."""
        ...


# --- Weave's replay buffer and workflow log (#306) ---------------------------------------------

SseEventType = Literal[
    "message.started", "message.completed", "message.stopped", "error", "thinking.delta",
    "text.delta", "block", "citation", "tool.started", "tool.finished", "research.step",
    "heartbeat",
]  # fmt: skip  # contracts/sse/events.schema.json; migration 0019 has the same list
SSE_EVENT_TYPES: frozenset[str] = frozenset(get_args(SseEventType))
REPLAY_WINDOW = timedelta(minutes=5)  # contracts/sse: a 5-minute server replay buffer
EVENT_PAYLOAD_BYTES = 65536

WorkflowStepType = Literal[
    "classify", "rewrite", "route", "retrieve", "generate", "verify", "tool_call", "approval",
    "feedback",
]  # fmt: skip
WORKFLOW_STEP_TYPES: frozenset[str] = frozenset(get_args(WorkflowStepType))
STEP_KEY = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
STEP_PAYLOAD_BYTES = 262144


@dataclass(frozen=True, slots=True)
class BufferedEvent:
    """One SSE event: its `seq` (the Last-Event-ID), type and the body Weave authored."""

    seq: int
    event_type: SseEventType
    payload: Mapping[str, object]


def _json_object(payload: Mapping[str, object], limit: int, what: str) -> str:
    """The payload as JSON text, or ValueError: an object, serialisable, within `limit` bytes."""
    value = cast("object", payload)  # untyped callers too
    if not isinstance(value, Mapping):
        raise ValueError(f"{what} payload must be a JSON object")
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{what} payload is not JSON") from e
    if len(encoded.encode()) > limit:
        raise ValueError(f"{what} payload is over {limit} bytes")
    return encoded


def check_event(event: BufferedEvent) -> str:
    """Validate one SSE event for the replay buffer; returns its payload as JSON text."""
    seq = cast("object", event.seq)
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise ValueError("an event seq is a non-negative integer")
    if event.event_type not in SSE_EVENT_TYPES:
        raise ValueError("not one of the twelve SSE event types")
    return _json_object(event.payload, EVENT_PAYLOAD_BYTES, "event")


def check_step(step_key: str, step_type: str, payload: Mapping[str, object]) -> str:
    """Validate one workflow step; returns its payload as JSON text."""
    key = cast("object", step_key)
    if not isinstance(key, str) or not STEP_KEY.fullmatch(key):
        raise ValueError("bad step key: lowercase letters, digits and _.:- up to 128")
    if step_type not in WORKFLOW_STEP_TYPES:
        raise ValueError("not a known workflow step type")
    return _json_object(payload, STEP_PAYLOAD_BYTES, "step")


class MessageEventBuffer(Protocol):
    """Weave's SSE replay buffer, `conversation.message_event` (migration 0019).

    `message_id` is the id the SSE events carry. Events belong to the chat the answer streams
    into: only that chat's owner appends or replays them, and only while the chat is not
    deleted. An event can be replayed for `REPLAY_WINDOW` after it was buffered, no longer.
    Payloads are the event bodies Weave authored, already masked at ingress (I-6).
    """

    async def append(
        self, who: Requester, chat_id: UUID, message_id: UUID, event: BufferedEvent
    ) -> bool:
        """Buffer one event. False when `(message_id, seq)` is already buffered (a retry).
        LookupError when the chat is not the caller's or is deleted; ValueError for a bad
        seq, event type or payload."""
        ...

    async def replay(
        self, who: Requester, message_id: UUID, after_seq: int = -1
    ) -> list[BufferedEvent]:
        """Events with `seq > after_seq` (Last-Event-ID), in seq order, from the last five
        minutes. `[]` when there are none, they expired, or they are not the caller's."""
        ...


@dataclass(frozen=True, slots=True)
class WorkflowStep:
    step_key: str
    step_type: WorkflowStepType
    payload: dict[str, object]
    created_at: datetime


class WorkflowStepLog(Protocol):
    """Weave's durable, append-only workflow log, `conversation.workflow_step` (migration 0019).

    Each person reads and writes only their own steps. `(workflow_id, step_key)` is unique, so
    recording a step again is a no-op (an idempotent retry). Kept 180 days (I-11).
    """

    async def record(
        self,
        who: Requester,
        workflow_id: UUID,
        step_key: str,
        step_type: WorkflowStepType,
        payload: Mapping[str, object],
    ) -> bool:
        """True when recorded; False when the step was already there. ValueError for a bad
        step key, step type or payload."""
        ...

    async def steps(self, who: Requester, workflow_id: UUID) -> list[WorkflowStep]:
        """The workflow's steps in the order they were recorded; `[]` if not the caller's."""
        ...


# --- personal file space (web/files, Utinix Files) -------------------------------------------
# Each user's own tree of folders and files; shared with people or directory groups, view or
# edit. The bytes are stored objects owned by `user_space`/<owner>, scanned before download.

FileAccess = Literal["owner", "edit", "view"]
EntryKind = Literal["folder", "file"]
ScanState = Literal["pending", "clean", "blocked"]
# How far Lens has read the file into the caller's own chats (the lens file flow, ADR 0035):
# `reading` while any attachment waits, `read` once one is ready, `failed` when none could be.
ReadState = Literal["reading", "read", "failed"]
DEFAULT_QUOTA_BYTES = 5 * 1024**3  # 5 GB a user unless a platform admin sets another limit
TRASH_DAYS = 30


class FileExistsInFolderError(Exception):
    """Another live entry in this folder already has that name (case-insensitive)."""


class QuotaExceededError(Exception):
    """The upload would take the owner's space past their limit."""


class FileNotReadyError(Exception):
    """The file is still being scanned; it can be downloaded once it is clean."""


@dataclass(frozen=True, slots=True)
class FileEntry:
    id: UUID
    owner_id: UUID
    parent_id: UUID | None
    kind: EntryKind
    name: MaskedText
    access: FileAccess  # what the caller may do with it
    created_at: datetime
    updated_at: datetime
    size_bytes: int | None = None  # files only
    mime: str | None = None
    scan: ScanState | None = None
    trashed_at: datetime | None = None
    shared: bool = False  # has at least one share (shown to the owner)
    object_id: UUID | None = None  # the stored bytes; files only, never sent to a browser
    reading: ReadState | None = None  # None: never attached to one of the caller's chats


@dataclass(frozen=True, slots=True)
class FileShare:
    id: UUID
    entry_id: UUID
    access: Literal["view", "edit"]
    created_at: datetime
    user_id: UUID | None = None
    group: str | None = None
    user_name: str | None = None  # the person's directory name, when known


@dataclass(frozen=True, slots=True)
class SpaceUsage:
    files: int
    bytes: int
    trashed_bytes: int
    bytes_limit: int


@dataclass(frozen=True, slots=True)
class UserSpaceUsage:
    """One person's totals for the admin page: counts and bytes, never file names (I-1)."""

    user_id: UUID
    files: int
    bytes: int
    trashed_bytes: int
    bytes_limit: int
    name: str | None = None  # the person's directory name, when known


@dataclass(frozen=True, slots=True)
class DirectoryMatch:
    """Someone or a group to share with: a person's id and name, or a group's name."""

    kind: Literal["person", "group"]
    name: str
    id: UUID | None = None  # people only


class FileSpace(Protocol):
    """A person's files. Every call is for one `Caller` (org, user, groups, roles)."""

    async def children(self, who: Caller, parent: UUID | None) -> list[FileEntry]:
        """Folders first, then files, by name. `parent=None` is the caller's own top level.
        `LookupError` when the folder is not one the caller can see."""
        ...

    async def get(self, who: Caller, entry_id: UUID) -> FileEntry | None: ...

    async def path(self, who: Caller, entry_id: UUID) -> list[FileEntry]:
        """The visible folders from the top down to `entry_id`, for breadcrumbs."""
        ...

    async def create_folder(self, who: Caller, parent: UUID | None, name: MaskedText) -> UUID: ...

    async def add_file(
        self, who: Caller, parent: UUID | None, name: MaskedText, data: Upload, mime: str
    ) -> UUID:
        """Stores the bytes (quarantined until scanned) and adds the entry. Into a folder shared
        with `edit`, the new file belongs to the folder's owner and counts against their quota.
        `mime` comes from the bytes, never from the client. `ValueError` for a bad name or
        `mime`; `LookupError` when the folder is gone, or it or a folder above it is in the
        trash."""
        ...

    async def read(self, who: Caller, entry_id: UUID) -> tuple[FileEntry, bytes]:
        """`FileNotReadyError` while scanning, `PermissionError` when blocked."""
        ...

    async def rename(self, who: Caller, entry_id: UUID, name: MaskedText) -> bool: ...

    async def move(self, who: Caller, entry_id: UUID, parent: UUID | None) -> bool:
        """Owner only, within their own space."""
        ...

    async def trash(self, who: Caller, entry_id: UUID) -> bool: ...

    async def restore(self, who: Caller, entry_id: UUID) -> bool:
        """Back where it was, or to the top level when any folder above it is in the trash.
        `FileExistsInFolderError` if the name is taken there now."""
        ...

    async def trashed(self, who: Caller) -> list[FileEntry]: ...

    async def share(
        self,
        who: Caller,
        entry_id: UUID,
        access: Literal["view", "edit"],
        *,
        user_id: UUID | None = None,
        group: str | None = None,
    ) -> UUID:
        """Owner only. Sharing again with the same person or group changes the access."""
        ...

    async def unshare(self, who: Caller, share_id: UUID) -> bool: ...

    async def shares(self, who: Caller, entry_id: UUID) -> list[FileShare]: ...

    async def shared_with_me(self, who: Caller) -> list[FileEntry]:
        """Entries shared directly with the caller or their groups, not their own."""
        ...

    async def directory(self, who: Caller, query: str, limit: int = 10) -> list[DirectoryMatch]:
        """Active people (by name or email) and groups (by name) in the caller's organisation
        whose name contains `query`, for the share dialog. Never the caller."""
        ...

    async def usage(self, who: Caller) -> SpaceUsage: ...

    async def usage_by_user(self, who: Caller) -> list[UserSpaceUsage]:
        """`platform_admin` and `auditor` only; everyone else gets an empty list."""
        ...

    async def set_quota(self, who: Caller, user_id: UUID, bytes_limit: int) -> None:
        """`platform_admin` only (`PermissionError` otherwise)."""
        ...

    async def purge_trash(self, now: datetime, limit: int = 100) -> int:
        """Worker: delete entries trashed more than `TRASH_DAYS` ago and release bytes no
        entry uses any more. Returns how many trashed entries were purged."""
        ...


# ---------------------------------------------------------------- ADR 0029 artifacts

# Document is a block answer kept under the same I-4 rules as a chat answer; Code is plain
# source from the general lane (ADR 0021), may not state utility rules.
ArtifactType = Literal["Document", "Code"]

# Per-version body cap. ADR 0029 decision 3 (as amended on #169): the body is a column of its
# ``conversation.artifact_version`` row, in Postgres like chat message text; no object store.
# 64 KiB covers a long document or a code file comfortably; anything larger is a sign the model
# is streaming prose that should be chunked, not stored as one artifact.
MAX_ARTIFACT_VERSION_BYTES = 64 * 1024
# Title cap in characters; mirrors the ``length(title) <= 200`` CHECK on conversation.artifact.
MAX_ARTIFACT_TITLE_CHARS = 200


@dataclass(frozen=True, slots=True)
class ArtifactCitation:
    """One citation stored with an artifact version. Mirrors ``NewCitation`` on a chat reply:
    the artifact's body references these quotes the same way a chat answer does."""

    chunk_id: UUID
    document_version_id: UUID
    title: str
    quote: MaskedText  # masked at verify-time, as per I-6; stored as-is


@dataclass(frozen=True, slots=True)
class NewArtifact:
    """A body Weave has already produced and checked (I-4), ready to be stored. The caller
    passes ``body`` already Shield-masked (I-6); Vault stores it verbatim."""

    chat_id: UUID
    message_id: UUID
    type: ArtifactType
    title: MaskedText  # masked (I-6); may be empty — the model does not always name them
    body: MaskedText  # ≤ MAX_ARTIFACT_VERSION_BYTES bytes utf-8
    citations: tuple[ArtifactCitation, ...]  # may be empty for a Code artifact


@dataclass(frozen=True, slots=True)
class StoredArtifact:
    """One row of ``conversation.artifact`` + the ``current_version`` from
    ``conversation.artifact_version``, as a reader sees it. The body itself is not here —
    the reader fetches it with ``get_version(..., with_body=True)``."""

    id: UUID
    chat_id: UUID
    message_id: UUID
    type: ArtifactType
    title: MaskedText
    current_version: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ArtifactVersion:
    """One row of ``conversation.artifact_version``. ``body`` is included only when the
    caller asked for it: the list route returns metadata, the single-version route the body."""

    artifact_id: UUID
    version: int
    size_bytes: int
    citations: tuple[ArtifactCitation, ...]
    created_at: datetime
    created_by: UUID  # the Keystone user_id of the author (I-1: logs use HMAC, not this)
    body: MaskedText | None = None


@dataclass(frozen=True, slots=True)
class ArtifactPage:
    """A page of ``list_mine``. ``cursor`` is opaque and, when not None, is the token the
    next call passes as ``cursor`` to continue; None means no more rows."""

    items: tuple[StoredArtifact, ...]
    cursor: str | None


class ArtifactRepository(Protocol):
    """Document / Code artifacts (ADR 0029). Owner-only reads and writes (I-5).

    Weave's flow: ``create`` after the body has passed its I-4 + I-6 checks, then emit the
    ``block {type:"art", artifactId}``. Nothing reaches the SSE wire before the row is
    stored and checked (ADR 0029 decision 4).

    Cross-user reads are indistinguishable from "not found": methods return ``None`` or
    ``[]``, never raise, so the API can map them to 404 without leaking existence (I-5)."""

    async def create(self, who: Requester, new: NewArtifact) -> StoredArtifact:
        """Insert the artifact and its version 1 (body included) in one transaction, return
        the stored row. Raises ``LookupError`` when the chat is not this user's (the API
        maps that to 404, same as every other chat read). ``ValueError`` for a malformed
        body, a title that is not ``MaskedText`` or is over ``MAX_ARTIFACT_TITLE_CHARS``, or a
        body over the size cap."""
        ...

    async def get(
        self, who: Requester, artifact_id: UUID, *, with_body_version: int | None = None
    ) -> StoredArtifact | None:
        """Return the stored row, or ``None`` if not this user's or missing. The body is
        fetched separately via ``get_version`` so the list and the single-version routes
        share one metadata read. ``with_body_version`` is accepted and ignored."""
        ...

    async def get_version(
        self, who: Requester, artifact_id: UUID, version: int, *, with_body: bool = False
    ) -> ArtifactVersion | None:
        """One version's metadata, optionally with the body (read from its version row).
        ``None`` for not-this-user or missing version."""
        ...

    async def list_versions(self, who: Requester, artifact_id: UUID) -> list[ArtifactVersion]:
        """All versions of one artifact, newest first, without bodies. ``[]`` for
        not-this-user or missing."""
        ...

    async def list_mine(
        self,
        who: Requester,
        *,
        limit: int = 50,
        cursor: str | None = None,
        artifact_type: str | None = None,
        q: str | None = None,
    ) -> ArtifactPage:
        """The caller's artifacts, newest first. ``limit`` clamped to ``[1, 200]``;
        ``cursor`` opaque. ``artifact_type`` filters by ``Document`` or ``Code`` (anything
        else matches nothing — a client bug returns an empty page rather than a 400).
        ``q`` is a case-insensitive substring match on the masked title (I-6: the title is
        already masked at ingress, so no raw PII reaches the search). Covers the
        ``GET /api/v1/artifacts`` route's ``mine`` scope."""
        ...


def check_new_artifact(new: NewArtifact) -> None:
    """Shared by the Postgres repository and its fake, so both refuse the same input.

    Does NOT verify citations against sources — that is Weave's I-4 check, done before the
    body ever reaches Vault. This function only enforces the storage-shape invariants."""
    require_masked(new.title, "artifact title")
    require_masked(new.body, "artifact body")
    body_bytes = new.body.value.encode("utf-8")
    if not body_bytes:
        raise ValueError("artifact body must not be empty")
    if "\x00" in new.body.value or "\x00" in new.title.value:
        raise ValueError("artifact title and body must not contain NUL")  # Postgres text cannot
    if len(new.title.value) > MAX_ARTIFACT_TITLE_CHARS:
        raise ValueError(f"artifact title is over {MAX_ARTIFACT_TITLE_CHARS} characters")
    if len(body_bytes) > MAX_ARTIFACT_VERSION_BYTES:
        raise ValueError(
            f"artifact body is {len(body_bytes)} bytes, "
            f"over the {MAX_ARTIFACT_VERSION_BYTES}-byte cap"
        )
    for c in new.citations:
        require_masked(c.quote, "artifact citation quote")
