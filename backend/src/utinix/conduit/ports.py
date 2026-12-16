"""Ports Conduit offers (``GatewayPort``) and the ones it consumes.

Keystone, Policy and Vault have not published their ports yet, so the minimum Conduit needs from
each is stated here as a Protocol. Their real types satisfy these structurally; nothing in
Conduit changes when they land. Message, alias and event types are Cortex's, so a caller in a
sibling layer (Weave) can match ``GatewayPort`` without importing Conduit.

Every port has a fake in ``fakes.py`` with production semantics.

Owner: Conduit (Dasharatha).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable
from uuid import UUID

from utinix.cortex.ports import ChatAlias, ChatEvent, ChatResult, Message, OutputSchema

GENERAL_ROUTE = "general"

GatewayOutcome = Literal[
    "ok",
    "unauthenticated",
    "invalid_request",
    "request_too_large",
    "forbidden",
    "policy_unavailable",
    "rate_limited",
    "overloaded",
    "circuit_open",
    "timeout",
    "unavailable",
    "bad_output",
    "cancelled",
    "error",
]


@runtime_checkable
class Caller(Protocol):
    """The verified caller. Built only by Keystone from the session (I-2), never from a body.

    Keystone's ``Principal`` satisfies this structurally.
    """

    @property
    def user_id(self) -> str: ...

    @property
    def groups(self) -> frozenset[str]: ...

    @property
    def department(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class Route:
    """AD-GW-02: a named set of aliases callers may use. P0 has one, ``general``, read-only."""

    name: str
    aliases: frozenset[ChatAlias]


@dataclass(frozen=True, slots=True)
class GatewayRequestRecord:
    """One request-log row (AD-GW-10). Numbers, enums and an HMAC: never content (I-1).

    Written for every request that names a caller, including denied ones, so the console can
    show who was shed and why.
    """

    request_id: UUID
    started_at: datetime  # timezone-aware UTC
    route: str
    alias: str
    model: str | None  # the served model id, known only after Cortex finishes
    user_hmac: str
    department: str | None
    reserved_tokens: int
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    first_token_ms: int | None
    outcome: GatewayOutcome


class Clock(Protocol):
    """Time source. Injected so limits are testable without sleeping."""

    def monotonic(self) -> float: ...

    def now(self) -> datetime:
        """Timezone-aware UTC wall time."""
        ...


class GatewayPolicyPort(Protocol):
    """``policy.get("gateway.*", scope)`` from Policy (Kartick).

    Values change only through an approved four-eyes ChangeRequest (I-9). Raises on any failure;
    Conduit treats every failure as a denial.
    """

    async def get(self, key: str, scope: str) -> Mapping[str, object]: ...


class GatewayRequestSink(Protocol):
    """Where request-log rows go: Vault's ``GatewayRequestRepository`` (Indra)."""

    async def write(self, record: GatewayRequestRecord) -> None: ...


@runtime_checkable
class GatewayFailure(Protocol):
    """What a sibling layer needs from a gateway error, without importing Conduit (ADR 0012).

    Weave and Conduit are independent layers, so Weave cannot import ``GatewayError``. Every
    ``GatewayError`` satisfies this Protocol; Weave declares the same one in its own ports,
    checks a caught exception with ``isinstance`` and sends ``sse_error()`` as the SSE ``error``
    event, re-raising anything else.
    """

    @property
    def code(self) -> str: ...

    @property
    def retry_after_s(self) -> int | None: ...

    def sse_error(self) -> dict[str, object]: ...


@runtime_checkable
class GatewayPort(Protocol):
    """The single front door for chat generation (offered to Weave).

    Admission failures raise a ``GatewayError`` before the first event; upstream failures raise
    one mid-stream. The stream yields Cortex's events unchanged: text, then one ``Finished``.
    """

    def stream(
        self,
        caller: Caller,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
    ) -> AsyncIterator[ChatEvent]: ...

    async def complete(
        self,
        caller: Caller,
        alias: ChatAlias,
        messages: Sequence[Message],
        *,
        output: OutputSchema | None = None,
        max_tokens: int | None = None,
    ) -> ChatResult: ...
