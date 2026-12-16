"""Ports Vault offers to other layers. See ADR 0006 for the retrieval rules.

Owner: Vault (Indra).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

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


class ChunkRepository(Protocol):
    """The write path for Lens and Relay (runs as `utinix_worker`).

    `publish_version` is atomic: it closes the validity of the current version, its chunks and
    its clauses at `effective_from` and opens the new version from that instant, so retrieval
    never sees two current versions or none. Errors raise; writers must know they failed.
    """

    async def publish_version(
        self,
        org_id: UUID,
        document_id: UUID,
        chunks: Sequence[NewChunk],
        effective_from: datetime,
    ) -> UUID: ...


def validate_new_chunks(chunks: Sequence[NewChunk], effective_from: datetime) -> None:
    """Reject input that would create unreachable or over-shared chunks."""
    require_aware(effective_from)
    if not chunks:
        raise ValueError("a version needs at least one chunk")
    for chunk in chunks:
        if not chunk.audience or any(not g or "," in g for g in chunk.audience):
            raise ValueError("audience must be non-empty group names without commas")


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


class GatewayRequestRepository(Protocol):
    """Conduit's `GatewayRequestSink`: appends one row per request (runs as `utinix_api`).

    Rows are append-only. A naive `started_at` raises `ValueError` before any query; storage
    errors raise, and Conduit decides what to do (it logs and keeps serving).
    """

    async def write(self, record: GatewayRequestRow) -> None: ...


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
